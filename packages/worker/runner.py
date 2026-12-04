"""Run one queued analysis task on a worker login (a member of `sentinel_worker`).

acquire a fenced lease -> read the task and its evidence through the definer functions
-> run the registered handler -> store the result (`submit_result`). Each step is its own
short transaction. A handler that refuses the task ends it as failed_final; any other
handler error as failed_retryable. A permission error while reading is reported as
`permission_denied` (dead-lettered, never retried, see packages/database/retries.py).
If the connection drops while the result is being stored, the worker cannot know
whether it was: it re-sends the same result on the same lease, which the database
acknowledges as `duplicate` if the first attempt committed.
"""

from enum import StrEnum
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, OperationalError

from packages.database import leases
from packages.database.outbox import claim_jobs
from packages.worker.handlers import Evidence, HandlerRefused, Work, handle

HALTED = "55000"  # lease_lost / stopped / run_not_open


class Processed(StrEnum):
    STORED = "stored"
    DUPLICATE = "duplicate"
    BLOCKED = "blocked"  # authorization changed after queueing; no lease was given
    FAILED_FINAL = "failed_final"
    FAILED_RETRYABLE = "failed_retryable"
    STOPPED = "stopped"  # the lease was revoked or halted (cancel or stop) mid-task


def _evidence(connection: Connection, lease: UUID) -> list[Evidence]:
    rows = connection.execute(
        text("SELECT * FROM sentinel.leased_evidence(:lease)"), {"lease": lease}
    ).all()
    return [Evidence(*row) for row in rows]


def process(engine: Engine, task_id: UUID, ttl: int = leases.DEFAULT_TTL) -> Processed:
    with engine.begin() as connection:
        lease = leases.acquire(connection, task_id, ttl)
    if lease is None:
        return Processed.BLOCKED
    try:
        with engine.begin() as connection:
            task = leases.leased_task(connection, lease)
            evidence = _evidence(connection, lease)
    except DBAPIError as error:
        if _sqlstate(error) == HALTED:
            return Processed.STOPPED
        if _sqlstate(error) != "42501":
            raise
        with engine.begin() as connection:
            leases.finish(connection, lease, "failed_final", "permission_denied")
        return Processed.FAILED_FINAL
    work = Work(task.task_id, task.task_type, task.input, tuple(evidence))
    try:
        result = handle(work)
    except HandlerRefused as refused:
        with engine.begin() as connection:
            leases.finish(connection, lease, "failed_final", str(refused))
        return Processed.FAILED_FINAL
    except Exception as error:  # noqa: BLE001 - any handler fault is reported, not raised
        with engine.begin() as connection:
            leases.finish(
                connection,
                lease,
                "failed_retryable",
                f"handler_error:{type(error).__name__}",
            )
        return Processed.FAILED_RETRYABLE
    reason = f"{task.task_type} evidence organised"
    try:
        try:
            with engine.begin() as connection:
                status = leases.submit_result(connection, lease, result, reason)
        except OperationalError as error:
            if _sqlstate(error) == HALTED:
                raise  # refused (lease lost or halted), not an uncertain delivery
            # Outcome unknown (for example the connection dropped around the commit):
            # re-send once; 'duplicate' means the first attempt was stored.
            with engine.begin() as connection:
                status = leases.submit_result(connection, lease, result, reason)
    except DBAPIError as error:
        if _sqlstate(error) == HALTED:
            return Processed.STOPPED  # cancelled or stopped meanwhile: nothing stored
        raise
    return Processed(status)


def _sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None)


def maintain(engine: Engine, lost_after_seconds: int = 300) -> tuple[int, int]:
    """Housekeeping a worker runs between drains (H-02): reclaim expired leases,
    then re-offer queued work whose dispatcher was lost. Returns both counts."""
    with engine.begin() as connection:
        expired = leases.recover_expired(connection)
    with engine.begin() as connection:
        reoffered = leases.reconcile_outbox(connection, lost_after_seconds)
    return expired, reoffered


def drain(engine: Engine, limit: int = 10) -> dict[UUID, Processed]:
    """Claim up to `limit` dispatched job intents and process each task once."""
    with engine.begin() as connection:
        intents = claim_jobs(connection, limit)
    outcomes: dict[UUID, Processed] = {}
    for intent in intents:
        try:
            outcomes[intent.task_id] = process(engine, intent.task_id)
        except DBAPIError:
            # For example the task was cancelled or leased elsewhere meanwhile; an
            # expired lease is recovered by recover_expired_leases().
            continue
    return outcomes
