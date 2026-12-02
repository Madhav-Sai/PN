"""Pause and resume a run.

Pausing (`running` -> `paused`) stops new work at once: the database refuses new
tasks, queueing and leases in a paused run (`run_not_open`, migration 0047). A lease
already held finishes normally.

Resuming (`paused` -> `running`) is refused, and the run stays paused, unless:
* the engagement is not stopped or closed, the global stop is off, and an approved
  scope revision is in force now (`authorized_scope`);
* that revision is the one the run started under (`runs.scope_revision`) and the one
  every live task of the run was authorized under.
Then each task awaiting approval goes back through the approval boundary
(`resume_after_approval`): an approval that expired, was rejected or names another
scope revision or input cannot queue its task. A refused resume is audited as
`run.resume_denied`.
"""

from dataclasses import dataclass, field
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Row

from packages.database.audit import Outcome, record_event
from packages.database.models import Run, Task
from packages.database.planner import require_planner
from packages.database.runs import TransitionRejected, move_run
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.database.task_policy import resume_after_approval
from packages.domain.identity import (
    EngagementUUID,
    MembershipRole,
    OrganizationId,
    UserId,
)
from packages.domain.runs import RunState, TaskState

# Tasks whose authorization a resumed run would rely on.
LIVE = (
    TaskState.AWAITING_APPROVAL,
    TaskState.QUEUED,
    TaskState.RUNNING,
    TaskState.FAILED_RETRYABLE,
)


@dataclass
class Resumed:
    run_version: int
    queued: list[UUID] = field(default_factory=list)
    redispatched: int = 0
    not_queued: dict[UUID, str] = field(default_factory=dict)


def redispatch_queued(
    connection: Connection, engagement_id: EngagementUUID, run_id: UUID | None = None
) -> int:
    """Reset dispatch on the current intent of every queued task (lead only)."""
    return int(
        connection.execute(
            text("SELECT sentinel.redispatch_queued(:engagement, :run)"),
            {"engagement": engagement_id, "run": run_id},
        ).scalar_one()
    )


def _locked_run(connection: Connection, run_id: UUID, state: RunState) -> Row[Any]:
    run = connection.execute(
        select(Run.state, Run.version, Run.engagement_id, Run.scope_revision)
        .where(Run.id == run_id)
        .with_for_update()
    ).one_or_none()
    if run is None:
        raise TransitionRejected("run_unavailable")
    if run.state != state:
        raise TransitionRejected(f"run_not_{state.value}:{run.state}")
    return cast("Row[Any]", run)


def pause_run(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    run_id: UUID,
    reason: str,
) -> int:
    require_planner(connection, org_id, actor)
    run = _locked_run(connection, run_id, RunState.RUNNING)
    return move_run(
        connection,
        org_id=org_id,
        actor=actor,
        run_id=run_id,
        to=RunState.PAUSED,
        reason=reason,
        expected_version=run.version,
    )


def resume_run(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    role: MembershipRole,
    run_id: UUID,
    reason: str,
) -> Resumed:
    require_planner(connection, org_id, actor)
    run = _locked_run(connection, run_id, RunState.PAUSED)

    def deny(problem: str) -> TransitionRejected:
        record_event(
            connection,
            org_id=org_id,
            actor=actor,
            action="run.resume_denied",
            object_type="run",
            object_id=run_id,
            outcome=Outcome.DENIED,
            reason=problem,
        )
        return TransitionRejected(problem)

    try:
        scope = authorized_scope(
            connection, EngagementUUID(run.engagement_id), lock=True
        )
    except ScopeDenied as denied:
        raise deny(f"scope_denied:{denied.reason.value}") from denied
    revisions = set(
        connection.execute(
            select(Task.scope_revision)
            .where(
                Task.run_id == run_id,
                Task.state.in_(LIVE),
                Task.scope_revision.is_not(None),
            )
            .distinct()
        ).scalars()
    )
    if run.scope_revision is None:
        raise deny("scope_unbound")
    revisions.add(run.scope_revision)
    if revisions != {scope.revision}:
        raise deny("scope_changed")
    version = move_run(
        connection,
        org_id=org_id,
        actor=actor,
        run_id=run_id,
        to=RunState.RUNNING,
        reason=reason,
        expected_version=run.version,
    )
    report = Resumed(version)
    # Queued tasks whose intent was dispatched while paused get a fresh dispatch.
    report.redispatched = redispatch_queued(
        connection, EngagementUUID(run.engagement_id), run_id
    )
    awaiting = connection.execute(
        select(Task.id)
        .where(Task.run_id == run_id, Task.state == TaskState.AWAITING_APPROVAL)
        .order_by(Task.created_at, Task.id)
    ).scalars()
    for task in list(awaiting):
        try:
            with connection.begin_nested():
                decision = resume_after_approval(
                    connection, org_id=org_id, actor=actor, role=role, task_id=task
                )
        except TransitionRejected as refused:
            report.not_queued[task] = refused.reason
            continue
        if decision.state is TaskState.QUEUED:
            report.queued.append(task)
        else:
            report.not_queued[task] = decision.state.value
    return report
