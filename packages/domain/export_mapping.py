"""Map a released report snapshot to an external reporting tool's draft findings.

The field template names the target fields and where each value comes from; it is
operator configuration, loaded from JSON. Mapping is a pure function of the snapshot,
so a dry run shows exactly what an export would send, field by field, with every
problem (missing required value, too long, too many items) and nothing sent anywhere.
Each mapped finding carries `pn_finding_id`, so a retry can find what it already
created (M6-16).
"""

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Source = Literal[
    "title",
    "cvss_vector",
    "rating",
    "summary",
    "severity_rationale",
    "affected_assets",
    "evidence_references",
    "finding_id",
]
DEFAULT_TEMPLATE = (
    Path(__file__).resolve().parents[1] / "integrations/finding-fields.v1.json"
)


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    source: Source
    required: bool = False
    max_length: Annotated[int, Field(ge=1, le=100_000)] | None = None
    max_items: Annotated[int, Field(ge=1, le=10_000)] | None = None


class FieldTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    template: str
    version: str
    verified_against: str | None
    note: str = ""
    fields: Annotated[tuple[FieldSpec, ...], Field(min_length=1, max_length=100)]


def load_template(path: Path = DEFAULT_TEMPLATE) -> FieldTemplate:
    template = FieldTemplate.model_validate(json.loads(path.read_text("utf-8")))
    names = [f.name for f in template.fields]
    if len(set(names)) != len(names):
        raise ValueError("field names must be unique")
    # The exporter reconciles on this exact field, so it must be named and sourced so.
    if not any(
        f.name == "pn_finding_id" and f.source == "finding_id" and f.required
        for f in template.fields
    ):
        raise ValueError(
            "a template must carry the finding ID as a required pn_finding_id field"
        )
    return template


def _value(source: str, finding: dict[str, Any]) -> Any:
    severity = finding["severity"]
    return {
        "title": finding["title"],
        "cvss_vector": severity["vector"],
        "rating": severity["rating"],
        "summary": finding["summary"],
        "severity_rationale": severity["rationale"],
        "affected_assets": [item["asset"] for item in finding["affected"]],
        "evidence_references": [
            f"{e['artifact_sha256']}:{e['locator']}" for e in finding["evidence"]
        ],
        "finding_id": finding["id"],
    }[source]


def map_finding(
    finding: dict[str, Any], template: FieldTemplate
) -> tuple[dict[str, Any], list[str]]:
    payload: dict[str, Any] = {}
    problems: list[str] = []
    for spec in template.fields:
        value = _value(spec.source, finding)
        empty = value is None or value == "" or value == []
        if empty:
            if spec.required:
                problems.append(f"{spec.name}: required value missing")
            continue
        if isinstance(value, str) and spec.max_length and len(value) > spec.max_length:
            problems.append(f"{spec.name}: longer than {spec.max_length} characters")
        if isinstance(value, list) and spec.max_items and len(value) > spec.max_items:
            problems.append(f"{spec.name}: more than {spec.max_items} items")
        payload[spec.name] = value
    return payload, problems


def dry_run(
    content: dict[str, Any],
    template: FieldTemplate,
    revoked: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """What an export of this snapshot would send. Nothing is sent. A finding that
    cites evidence revoked since the release is not exportable (H-09)."""
    findings = []
    for finding in sorted(content["findings"], key=lambda f: f["id"]):
        payload, problems = map_finding(finding, template)
        if any(str(e.get("artifact_id")) in revoked for e in finding["evidence"]):
            problems = [*problems, "evidence_revoked: cites revoked evidence"]
        findings.append(
            {"finding_id": finding["id"], "payload": payload, "problems": problems}
        )
    return {
        "template": template.template,
        "template_version": template.version,
        "template_verified_against": template.verified_against,
        "template_note": template.note,
        "findings": findings,
        "exportable": bool(findings) and not any(f["problems"] for f in findings),
    }
