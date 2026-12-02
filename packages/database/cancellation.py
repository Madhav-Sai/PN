"""Cancel or stop a run, including work a worker holds right now.

`halt_run` locks the run, moves it to `cancelled` or `stopped` (audited by the
lifecycle), then locks and cancels every task that has not finished. Cancelling a
`running` task revokes its lease in the same transaction (trigger
`task_lease_revoke`), so the worker's next heartbeat, read or result is refused with
`lease_lost`. From then on the database refuses new tasks, queueing and leases in the
run (`run_not_open`, migration 0047). Evidence already collected stays for analyst
review.

The emergency stops are wider and already exist: an engagement stop
(`POST /v1/engagements/{id}/stop`) and the operator's global stop
(`python -m packages.database.controls stop`). Both halt every live lease at its next
call and refuse new ones.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Connection

from packages.database.models import Run, Task
from packages.database.planner import require_planner
from packages.database.runs import TransitionRejected, move_run, move_task
from packages.domain.identity import OrganizationId, UserId
from packages.domain.runs import RunState, TaskState

HALTS = frozenset({RunState.CANCELLED, RunState.STOPPED})
CANCELLABLE = (
    TaskState.PROPOSED,
    TaskState.AWAITING_APPROVAL,
    TaskState.BLOCKED,
    TaskState.QUEUED,
    TaskState.RUNNING,
    TaskState.FAILED_RETRYABLE,
)


@dataclass(frozen=True)
class Halted:
    run_version: int
    cancelled: tuple[UUID, ...]
    leases_revoked: int


def halt_run(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    run_id: UUID,
    reason: str,
    to: RunState = RunState.CANCELLED,
) -> Halted:
    if to not in HALTS:
        raise ValueError("a run halts as cancelled or stopped")
    if not reason.strip():
        raise TransitionRejected("reason_required")
    require_planner(connection, org_id, actor)
    run = connection.execute(
        select(Run.state, Run.version).where(Run.id == run_id).with_for_update()
    ).one_or_none()
    if run is None:
        raise TransitionRejected("run_unavailable")
    version = move_run(
        connection,
        org_id=org_id,
        actor=actor,
        run_id=run_id,
        to=to,
        reason=reason,
        expected_version=run.version,
    )
    # Locked after the run: a lease taken meanwhile is committed first and then seen
    # here as running, so it is revoked too.
    tasks = connection.execute(
        select(Task.id, Task.state, Task.version)
        .where(Task.run_id == run_id, Task.state.in_(CANCELLABLE))
        .order_by(Task.id)
        .with_for_update()
    ).all()
    for task in tasks:
        move_task(
            connection,
            org_id=org_id,
            actor=actor,
            task_id=task.id,
            to=TaskState.CANCELLED,
            reason=f"run {to.value}: {reason}",
            expected_version=task.version,
        )
    return Halted(
        version,
        tuple(task.id for task in tasks),
        sum(task.state == TaskState.RUNNING for task in tasks),
    )
