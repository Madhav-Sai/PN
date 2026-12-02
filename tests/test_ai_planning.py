from uuid import UUID

import pytest

from packages.ai.planning import (
    MAX_MODEL_TASKS_PER_RUN,
    EngagementState,
    clean_text,
    prerequisite_problems,
    safe_code,
    safe_reason,
    task_input,
)
from packages.ai.triage import TaskProposal, TaskType

ENGAGEMENT = UUID("7d1f3c1e-0000-4000-8000-000000000001")
ASSET = UUID("7d1f3c1e-0000-4000-8000-0000000000a1")
OTHER = UUID("7d1f3c1e-0000-4000-8000-0000000000a2")
EVIDENCE = UUID("7d1f3c1e-0000-4000-8000-0000000000e1")


def proposal(task_type=TaskType.REVIEW_INVENTORY, **changes):
    values = {
        "task_type": task_type,
        "engagement_id": ENGAGEMENT,
        "scope_revision": 2,
        "asset_ids": [ASSET],
        "evidence_ids": [EVIDENCE],
        "summary": "Review exposed services.",
        "uncertainty": "low",
    }
    values.update(changes)
    return TaskProposal(**values)


def state(**changes):
    values = {
        "evidence_assets": {EVIDENCE: ASSET},
        "open_findings": 0,
        "methodology_checks": 0,
        "live_review_tasks": 0,
        "completed_tasks": 0,
        "model_tasks_in_run": 0,
    }
    values.update(changes)
    return EngagementState(**values)


@pytest.mark.parametrize(
    ("item", "facts", "expected"),
    [
        (proposal(), state(), []),
        (
            proposal(asset_ids=[]),
            state(),
            ["asset_required", "evidence_asset_not_listed"],
        ),
        (proposal(asset_ids=[OTHER]), state(), ["evidence_asset_not_listed"]),
        (proposal(TaskType.REVIEW_FINDING), state(), ["no_open_finding"]),
        (proposal(TaskType.REVIEW_FINDING), state(open_findings=1), []),
        (proposal(TaskType.REVIEW_COVERAGE), state(), ["no_methodology_checks"]),
        (proposal(TaskType.REVIEW_COVERAGE), state(methodology_checks=3), []),
        (proposal(TaskType.DRAFT_REPORT), state(), ["review_not_finished"]),
        (
            proposal(TaskType.DRAFT_REPORT),
            state(completed_tasks=2, live_review_tasks=1),
            ["review_not_finished"],
        ),
        (proposal(TaskType.DRAFT_REPORT), state(completed_tasks=2), []),
        (
            proposal(TaskType.REQUEST_ANALYST_EVIDENCE, asset_ids=[], evidence_ids=[]),
            state(),
            [],
        ),
        (
            proposal(),
            state(model_tasks_in_run=MAX_MODEL_TASKS_PER_RUN),
            ["model_task_limit"],
        ),
    ],
)
def test_prerequisites(item, facts, expected):
    assert prerequisite_problems(item, facts) == expected


def test_task_input_is_references_only_and_order_independent():
    second = UUID("7d1f3c1e-0000-4000-8000-0000000000e2")
    one = task_input(proposal(evidence_ids=[EVIDENCE, second], summary="a"))
    two = task_input(proposal(evidence_ids=[second, EVIDENCE], summary="b"))
    assert one == two
    assert set(one) == {"origin", "scope_revision", "asset_ids", "evidence_ids"}
    assert one["origin"] == "model"


def test_reason_strips_control_and_bidi_characters():
    hostile = "Clear\x1b[2J screen ‮evil‬\nnext​ line " + "x" * 600
    reason = safe_reason(proposal(summary=hostile[:1200], uncertainty="high"))
    assert reason.startswith("model (high uncertainty): Clear [2J screen evil next")
    assert not any(ord(c) < 32 or 0x7F <= ord(c) < 0xA0 for c in reason)
    assert not set(reason) & {"‮", "‬", "​"}
    assert len(reason) <= 500


def test_clean_text_strips_control_and_bidi_but_can_keep_lines():
    hostile = "Open\x1b[2J port\u202e 22\u200b\n\nRestrict\tSSH \x07"
    assert clean_text(hostile) == "Open [2J port 22 Restrict SSH"
    assert clean_text(hostile, keep_newlines=True) == (
        "Open [2J port 22\n\nRestrict SSH"
    )


def test_safe_code_keeps_only_code_characters():
    assert safe_code("rejected: field 'x\n<script>' unknown") == (
        "rejected: field ?x??script?? unknown"
    )
    assert safe_code("a" * 300) == "a" * 120
    assert safe_code("scope_denied:global_stop, run_not_open") == (
        "scope_denied:global_stop, run_not_open"
    )
