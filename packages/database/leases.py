"""Worker-side calls for fenced task leases. Use a `sentinel_worker` login only."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

DEFAULT_TTL = 120

Outcome = Literal["evidence_collected", "failed_retryable", "failed_final"]


@dataclass(frozen=True)
class LeasedTask:
    task_id: UUID
    org_id: UUID
    engagement_id: UUID
    task_type: str
    input: dict[str, object]


def acquire(connection: Connection, task_id: UUID, ttl: int = DEFAULT_TTL) -> UUID:
    lease: UUID = connection.execute(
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


def recover_expired(connection: Connection) -> int:
    count: int = connection.execute(
        text("SELECT sentinel.recover_expired_leases()")
    ).scalar_one()
    return count
