"""Run and task lifecycles (design/docs/04-agent-engine.md, "Task lifecycle").

The database holds the same transition tables and refuses anything else; this module is
the readable source and is compared against the database in the integration tests.
"""

from enum import StrEnum


class RunState(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskState(StrEnum):
    PROPOSED = "proposed"
    POLICY_CHECK = "policy_check"
    AWAITING_APPROVAL = "awaiting_approval"
    QUEUED = "queued"
    BLOCKED = "blocked"
    RUNNING = "running"
    EVIDENCE_COLLECTED = "evidence_collected"
    UNDER_REVIEW = "under_review"
    COMPLETED = "completed"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_FINAL = "failed_final"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"
    SUPERSEDED = "superseded"


R, T = RunState, TaskState

RUN_TRANSITIONS: frozenset[tuple[RunState, RunState]] = frozenset(
    {
        (R.CREATED, R.RUNNING),
        (R.CREATED, R.CANCELLED),
        (R.RUNNING, R.PAUSED),
        (R.RUNNING, R.COMPLETED),
        (R.RUNNING, R.STOPPED),
        (R.RUNNING, R.FAILED),
        (R.RUNNING, R.CANCELLED),
        (R.PAUSED, R.RUNNING),
        (R.PAUSED, R.STOPPED),
        (R.PAUSED, R.CANCELLED),
    }
)

TASK_TRANSITIONS: frozenset[tuple[TaskState, TaskState]] = frozenset(
    {
        (T.PROPOSED, T.POLICY_CHECK),
        (T.PROPOSED, T.CANCELLED),
        (T.PROPOSED, T.SUPERSEDED),
        (T.POLICY_CHECK, T.AWAITING_APPROVAL),
        (T.POLICY_CHECK, T.QUEUED),
        (T.POLICY_CHECK, T.BLOCKED),
        (T.POLICY_CHECK, T.REJECTED),
        (T.AWAITING_APPROVAL, T.QUEUED),
        (T.AWAITING_APPROVAL, T.BLOCKED),
        (T.AWAITING_APPROVAL, T.REJECTED),
        (T.AWAITING_APPROVAL, T.EXPIRED),
        (T.AWAITING_APPROVAL, T.CANCELLED),
        (T.BLOCKED, T.POLICY_CHECK),
        (T.BLOCKED, T.CANCELLED),
        (T.BLOCKED, T.SUPERSEDED),
        (T.QUEUED, T.RUNNING),
        (T.QUEUED, T.BLOCKED),
        (T.QUEUED, T.CANCELLED),
        (T.QUEUED, T.EXPIRED),
        (T.RUNNING, T.EVIDENCE_COLLECTED),
        (T.RUNNING, T.FAILED_RETRYABLE),
        (T.RUNNING, T.FAILED_FINAL),
        (T.RUNNING, T.CANCELLED),
        (T.FAILED_RETRYABLE, T.QUEUED),
        (T.FAILED_RETRYABLE, T.FAILED_FINAL),
        (T.FAILED_RETRYABLE, T.CANCELLED),
        (T.EVIDENCE_COLLECTED, T.UNDER_REVIEW),
        (T.UNDER_REVIEW, T.COMPLETED),
        (T.UNDER_REVIEW, T.REJECTED),
    }
)

TERMINAL_TASK_STATES = frozenset(
    {T.COMPLETED, T.FAILED_FINAL, T.CANCELLED, T.REJECTED, T.EXPIRED, T.SUPERSEDED}
)
TERMINAL_RUN_STATES = frozenset({R.COMPLETED, R.STOPPED, R.FAILED, R.CANCELLED})

# Registered analysis task types (design/contracts/task-proposal.schema.json).
TASK_TYPES = frozenset(
    {
        "review_inventory",
        "review_configuration_evidence",
        "review_advisory_applicability",
        "review_coverage",
        "review_finding",
        "draft_report",
        "request_analyst_evidence",
    }
)
