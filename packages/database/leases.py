"""Worker-side calls for fenced task leases. Use a `sentinel_worker` login only."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

DEFAULT_TTL = 120

# Success is reported only by submit_result, together with the result.
Outcome = Literal["failed_retryable", "failed_final"]


@dataclass(frozen=True)
class LeasedTask:
    task_id: UUID
    org_id: UUID
    engagement_id: UUID
    task_type: str
    input: dict[str, object]


def acquire(
    connection: Connection, task_id: UUID, ttl: int = DEFAULT_TTL
) -> UUID | None:
    """A lease, or None when the task's authorization changed after it was queued: the
    task has then been moved to blocked (commit the transaction to keep that)."""
    lease: UUID | None = connection.execute(
        text("SELECT sentinel.acquire_lease(:task, :ttl)"),
        {"task": task_id, "ttl": ttl},
    ).scalar_one()
    return lease


def heartbeat(
    connection: Connection, lease_id: UUID, ttl: int = DEFAULT_TTL
) -> datetime:
    until: datetime = connection.execute(
        text("SELECT sentinel.heartbeat_lease(:lease, :ttl)"),
        {"lease": lease_id, "ttl": ttl},
    ).scalar_one()
    return until


def leased_task(connection: Connection, lease_id: UUID) -> LeasedTask:
    row = connection.execute(
        text("SELECT * FROM sentinel.leased_task(:lease)"), {"lease": lease_id}
    ).one()
    return LeasedTask(*row)


def finish(
    connection: Connection, lease_id: UUID, outcome: Outcome, reason: str
) -> None:
    connection.execute(
        text("SELECT sentinel.finish_lease(:lease, :outcome, :reason)"),
        {"lease": lease_id, "outcome": outcome, "reason": reason},
    )


def reconcile_outbox(connection: Connection, older_than_seconds: int = 300) -> int:
    """Re-offer queued tasks whose dispatch was lost (H-02). Workers only."""
    count: int = connection.execute(
        text("SELECT sentinel.reconcile_outbox(make_interval(secs => :age))"),
        {"age": older_than_seconds},
    ).scalar_one()
    return count


def recover_expired(connection: Connection) -> int:
    count: int = connection.execute(
        text("SELECT sentinel.recover_expired_leases()")
    ).scalar_one()
    return count


def submit_result(
    connection: Connection, lease_id: UUID, result: dict[str, object], reason: str
) -> str:
    """Store the task's result once. Returns 'stored', or 'duplicate' for a repeat."""
    status: str = connection.execute(
        text("SELECT sentinel.submit_result(:lease, :result, :reason)").bindparams(
            bindparam("result", type_=JSONB)
        ),
        {"lease": lease_id, "result": result, "reason": reason},
    ).scalar_one()
    return status
