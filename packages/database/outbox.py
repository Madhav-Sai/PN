"""Dispatch job intents written by the outbox trigger.

`claim_jobs` runs on the dispatcher's own database login (not the API role). It locks
pending rows with SKIP LOCKED so concurrent dispatchers never take the same intent, and
marks them dispatched in the same transaction; if the dispatcher's transaction rolls
back, the intents become pending again.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.engine import Connection

from packages.database.models import JobOutbox

MAX_BATCH = 100


@dataclass(frozen=True)
class JobIntent:
    id: int
    org_id: UUID
    engagement_id: UUID
    run_id: UUID
    task_id: UUID
    task_version: int
    task_type: str
    input_hash: str


def claim_jobs(connection: Connection, limit: int = 10) -> list[JobIntent]:
    if not 1 <= limit <= MAX_BATCH:
        raise ValueError(f"limit must be 1-{MAX_BATCH}")
    rows = connection.execute(
        select(
            JobOutbox.id,
            JobOutbox.org_id,
            JobOutbox.engagement_id,
            JobOutbox.run_id,
            JobOutbox.task_id,
            JobOutbox.task_version,
            JobOutbox.task_type,
            JobOutbox.input_hash,
        )
        .where(JobOutbox.dispatched_at.is_(None))
        .order_by(JobOutbox.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    if rows:
        connection.execute(
            update(JobOutbox)
            .where(JobOutbox.id.in_([row.id for row in rows]))
            .values(dispatched_at=func.now())
        )
    return [JobIntent(*row) for row in rows]
