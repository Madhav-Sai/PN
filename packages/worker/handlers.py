"""Deterministic handlers for the registered analysis task types.

A handler receives the leased task's input and the stored evidence the database handed
to the worker for that task (`sentinel.leased_evidence`). It returns a bounded result of
references and cleaned metadata for an analyst to review. Handlers never decide a
finding, never contact a target, never run a command and never use the network; scanner
text is untrusted, so it is stripped of control characters and truncated.
"""

import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any
from uuid import UUID

RESULT_SCHEMA = "pn.analysis-result.v1"
MAX_ITEMS = 100
MAX_TEXT = 128
SERVICE_FIELDS = ("name", "product", "version", "extrainfo", "tunnel")


class HandlerRefused(Exception):
    """Permanent: the task cannot be handled as given (retrying will not help)."""


@dataclass(frozen=True)
class Evidence:
    observation_id: UUID
    asset_id: UUID
    asset: str
    protocol: str
    port: int
    state: str | None
    service: Mapping[str, Any] | None
    observed_at: datetime | None
    locator: str


@dataclass(frozen=True)
class Work:
    task_id: UUID
    task_type: str
    input: Mapping[str, Any]
    evidence: Sequence[Evidence]


type Handler = Callable[[Work], dict[str, Any]]


def clean(value: object) -> str | None:
    """Untrusted scanner text: printable, single-line and bounded."""
    if value is None:
        return None
    text = "".join(
        " " if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char
        for char in str(value)
    )
    text = " ".join(text.split())
    return text[:MAX_TEXT] or None


def _service(item: Evidence) -> dict[str, str | None]:
    source = item.service or {}
    return {field: clean(source.get(field)) for field in SERVICE_FIELDS}


def _endpoint(item: Evidence) -> dict[str, Any]:
    return {
        "observation_id": str(item.observation_id),
        "asset_id": str(item.asset_id),
        "asset": clean(item.asset),
        "protocol": clean(item.protocol),
        "port": item.port,
        "state": clean(item.state),
        "service": _service(item),
        "observed_at": item.observed_at.isoformat() if item.observed_at else None,
        "locator": clean(item.locator),
    }


def _base(work: Work, kind: str) -> dict[str, Any]:
    return {
        "schema": RESULT_SCHEMA,
        "kind": kind,
        "task_id": str(work.task_id),
        "check_id": clean(work.input.get("check_id")),
        "evidence_count": len(work.evidence),
        "truncated": len(work.evidence) > MAX_ITEMS,
        # Handlers only organise evidence; conclusions stay with the analyst.
        "requires_analyst_review": True,
    }


def _open(work: Work) -> list[Evidence]:
    return [item for item in work.evidence if (item.state or "") == "open"]


def review_inventory(work: Work) -> dict[str, Any]:
    open_items = _open(work)
    return {
        **_base(work, "inventory_review"),
        "open_endpoints": [_endpoint(item) for item in open_items[:MAX_ITEMS]],
        "other_states": sorted(
            {clean(item.state) or "unknown" for item in work.evidence} - {"open"}
        ),
    }


def review_configuration_evidence(work: Work) -> dict[str, Any]:
    return {
        **_base(work, "configuration_evidence"),
        "service_id": clean(work.input.get("service_id")),
        "endpoints": [_endpoint(item) for item in work.evidence[:MAX_ITEMS]],
    }


def review_advisory_applicability(work: Work) -> dict[str, Any]:
    versions = sorted(
        {
            (service["product"] or "", service["version"] or "")
            for service in (_service(item) for item in work.evidence)
            if service["product"] and service["version"]
        }
    )[:MAX_ITEMS]
    return {
        **_base(work, "advisory_applicability"),
        # Local evidence only: no external advisory lookup happens here.
        "version_evidence": [
            {"product": product, "version": version} for product, version in versions
        ],
        "observations": [str(item.observation_id) for item in work.evidence][
            :MAX_ITEMS
        ],
    }


def review_coverage(work: Work) -> dict[str, Any]:
    per_asset: dict[str, dict[str, int]] = {}
    for item in work.evidence:
        counts = per_asset.setdefault(str(item.asset_id), {})
        state = clean(item.state) or "unknown"
        counts[state] = counts.get(state, 0) + 1
    return {
        **_base(work, "coverage_review"),
        "assets": [
            {"asset_id": asset, "states": dict(sorted(states.items()))}
            for asset, states in sorted(per_asset.items())[:MAX_ITEMS]
        ],
    }


def review_finding(work: Work) -> dict[str, Any]:
    return {
        **_base(work, "finding_review"),
        "observations": [str(item.observation_id) for item in work.evidence][
            :MAX_ITEMS
        ],
    }


def request_analyst_evidence(work: Work) -> dict[str, Any]:
    return {
        **_base(work, "analyst_evidence_request"),
        "status": "awaiting_analyst_evidence",
    }


def draft_report(work: Work) -> dict[str, Any]:
    # Drafting text is analyst-led (M6); the worker only lists the cited evidence.
    return {
        **_base(work, "report_evidence"),
        "observations": [str(item.observation_id) for item in work.evidence][
            :MAX_ITEMS
        ],
    }


HANDLERS: Mapping[str, Handler] = MappingProxyType(
    {
        "review_inventory": review_inventory,
        "review_configuration_evidence": review_configuration_evidence,
        "review_advisory_applicability": review_advisory_applicability,
        "review_coverage": review_coverage,
        "review_finding": review_finding,
        "request_analyst_evidence": request_analyst_evidence,
        "draft_report": draft_report,
    }
)


def handle(work: Work) -> dict[str, Any]:
    handler = HANDLERS.get(work.task_type)
    if handler is None:
        raise HandlerRefused("unregistered_task_type")
    return handler(work)
