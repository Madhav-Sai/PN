"""Retry and dead-letter handling for failed analysis tasks.

A task fails as `failed_retryable` when its worker reports a transient fault or its
lease expires (the lease TTL is the task's timeout). `retry_failed` decides, per task:

* permission failures (`permission_denied...`) and failures after `MAX_ATTEMPTS`
  leases are dead-lettered: moved to `failed_final` with a `dead_letter:` reason and
  audited as `task.dead_lettered`. They are never retried.
* tasks still inside their back-off window (30 s, doubling per attempt, at most 15 min
  after the last lease ended) wait for a later call.
* the rest go back through the queue-boundary policy check (`requeue_task`), so a retry
  never outlives a stop, a revoked scope or a removed role.

An uncertain side effect (a worker cannot tell whether its result was stored) is
reconciled by re-sending the same result on the same lease: `submit_result` returns
`duplicate` for an identical stored result and refuses a different one, so the task
has exactly one logical result whatever the worker saw.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.engine import Connection

from packages.database.audit import Outcome, record_event
from packages.database.models import Task, TaskLease
from packages.database.planner import require_planner
from packages.database.runs import TransitionRejected, move_task
from packages.database.task_policy import requeue_task
from packages.domain.identity import MembershipRole, OrganizationId, UserId
from packages.domain.runs import TaskState

MAX_ATTEMPTS = 3
BASE_BACKOFF = timedelta(seconds=30)
MAX_BACKOFF = timedelta(minutes=15)
PERMANENT_PREFIXES = ("permission_denied", "unregistered_task_type")
MAX_BATCH = 100


def backoff(attempts: int) -> timedelta:
    delay: timedelta = BASE_BACKOFF * 2 ** max(attempts - 1, 0)
    return min(delay, MAX_BACKOFF)


@dataclass
class RetryReport:
    requeued: list[UUID] = field(default_factory=list)
    dead_lettered: list[UUID] = field(default_factory=list)
    waiting: list[UUID] = field(default_factory=list)
    # The queue-boundary policy said no: the task is now failed_final.
    refused: list[UUID] = field(default_factory=list)
    # The requeue could not happen now (e.g. the run is paused): still failed_retryable.
    deferred: list[UUID] = field(default_factory=list)


def _dead_letter(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    task_id: UUID,
    version: int,
    why: str,
) -> None:
    move_task(
        connection,
        org_id=org_id,
        actor=actor,
        task_id=task_id,
        to=TaskState.FAILED_FINAL,
        reason=f"dead_letter: {why}",
        expected_version=version,
    )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="task.dead_lettered",
        object_type="task",
        object_id=task_id,
        object_revision=version + 1,
        outcome=Outcome.FAILED,
        reason=why[:500],
    )


def retry_failed(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    role: MembershipRole,
    run_id: UUID,
    max_attempts: int = MAX_ATTEMPTS,
) -> RetryReport:
    require_planner(connection, org_id, actor)
    report = RetryReport()
    attempts = (
        select(
            TaskLease.task_id,
            func.count().label("attempts"),
            func.max(TaskLease.released_at).label("ended"),
        )
        .group_by(TaskLease.task_id)
        .subquery()
    )
    rows = connection.execute(
        select(
            Task.id,
            Task.version,
            Task.state_reason,
            func.coalesce(attempts.c.attempts, 0).label("attempts"),
            attempts.c.ended,
            func.now().label("now"),
        )
        .outerjoin(attempts, attempts.c.task_id == Task.id)
        .where(Task.run_id == run_id, Task.state == TaskState.FAILED_RETRYABLE)
        .order_by(Task.updated_at, Task.id)
        .limit(MAX_BATCH)
        .with_for_update(of=Task)
    ).all()
    for row in rows:
        reason = row.state_reason or ""
        if reason.startswith(PERMANENT_PREFIXES):
            _dead_letter(
                connection,
                org_id=org_id,
                actor=actor,
                task_id=row.id,
                version=row.version,
                why=f"permanent failure ({reason[:200]})",
            )
            report.dead_lettered.append(row.id)
        elif row.attempts >= max_attempts:
            _dead_letter(
                connection,
                org_id=org_id,
                actor=actor,
                task_id=row.id,
                version=row.version,
                why=f"{row.attempts} attempts exhausted",
            )
            report.dead_lettered.append(row.id)
        elif row.ended is not None and row.now < row.ended + backoff(row.attempts):
            report.waiting.append(row.id)
        else:
            try:
                with connection.begin_nested():
                    decision = requeue_task(
                        connection,
                        org_id=org_id,
                        actor=actor,
                        role=role,
                        task_id=row.id,
                    )
            except TransitionRejected:
                report.deferred.append(row.id)
                continue
            if decision.state is TaskState.QUEUED:
                report.requeued.append(row.id)
            else:
                report.refused.append(row.id)
    return report
