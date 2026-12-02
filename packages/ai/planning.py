"""Deterministic gates around a model's task proposal (no database, no model calls).

The model only suggests; these rules decide whether a suggestion may become a
proposed task. They never widen what the triage check already allowed.
"""

import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID

from packages.ai.triage import TaskProposal, TaskType

MAX_MODEL_TASKS_PER_RUN = 25
MAX_REASON = 500
ASSET_LEVEL = frozenset(
    {
        TaskType.REVIEW_INVENTORY,
        TaskType.REVIEW_CONFIGURATION_EVIDENCE,
        TaskType.REVIEW_ADVISORY_APPLICABILITY,
    }
)
_BIDI = re.compile("[؜‎‏‪-‮⁦-⁩]")


@dataclass(frozen=True)
class EngagementState:
    """Facts the server read in the same transaction, used for prerequisite checks."""

    evidence_assets: dict[UUID, UUID]  # offered evidence -> its asset
    open_findings: int
    methodology_checks: int
    live_review_tasks: int  # non-terminal tasks other than draft_report
    completed_tasks: int
    model_tasks_in_run: int


def prerequisite_problems(proposal: TaskProposal, state: EngagementState) -> list[str]:
    problems = []
    if state.model_tasks_in_run >= MAX_MODEL_TASKS_PER_RUN:
        problems.append("model_task_limit")
    task_type = proposal.task_type
    if task_type in ASSET_LEVEL:
        if not proposal.asset_ids:
            problems.append("asset_required")
        listed = set(proposal.asset_ids)
        if any(
            state.evidence_assets.get(item) not in listed
            for item in proposal.evidence_ids
        ):
            problems.append("evidence_asset_not_listed")
    if task_type is TaskType.REVIEW_FINDING and state.open_findings == 0:
        problems.append("no_open_finding")
    if task_type is TaskType.REVIEW_COVERAGE and state.methodology_checks == 0:
        problems.append("no_methodology_checks")
    if task_type is TaskType.DRAFT_REPORT and (
        state.live_review_tasks or not state.completed_tasks
    ):
        problems.append("review_not_finished")
    return problems


def task_input(proposal: TaskProposal) -> dict[str, object]:
    """References only, sorted, so the same suggestion always hashes the same."""
    return {
        "origin": "model",
        "scope_revision": proposal.scope_revision,
        "asset_ids": sorted(str(item) for item in proposal.asset_ids),
        "evidence_ids": sorted(str(item) for item in proposal.evidence_ids),
    }


def clean_text(value: str, *, keep_newlines: bool = False) -> str:
    """Untrusted (model) text for analysts: control and bidi characters removed."""
    kept = "\t\n" if keep_newlines else "\t"
    text = "".join(
        " " if unicodedata.category(char) in ("Cc", "Cf") and char not in kept else char
        for char in _BIDI.sub("", value)
    )
    if keep_newlines:
        return "\n".join(" ".join(line.split()) for line in text.split("\n")).strip()
    return " ".join(text.split())


def safe_code(value: str, limit: int = 120) -> str:
    """A problem description for audit and reasons: plain code characters only."""
    return re.sub(r"[^A-Za-z0-9_:.,= -]", "?", value)[:limit]


def safe_reason(proposal: TaskProposal) -> str:
    """Model text shown to analysts: control and bidi characters removed, bounded."""
    text = "".join(
        " " if unicodedata.category(char) in ("Cc", "Cf") and char not in "\t" else char
        for char in _BIDI.sub("", proposal.summary)
    )
    text = " ".join(text.split())
    prefix = f"model ({proposal.uncertainty} uncertainty): "
    return (prefix + text)[:MAX_REASON]
