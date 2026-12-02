"""Create runs and tasks and move them through their database-enforced lifecycles.

A refused transition is recorded as a denied audit event in the caller's transaction
(the attempted change itself is rolled back to a savepoint) and then raised.
"""

import hashlib
import json
from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from packages.database.audit import Outcome, record_event
from packages.database.models import Run, Task
from packages.domain.identity import EngagementId, OrganizationId, UserId
from packages.domain.runs import TASK_TYPES, RunState, TaskState

MAX_REASON = 500


class TransitionRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def task_input_hash(task_type: str, task_input: Mapping[str, object]) -> str:
    canonical = json.dumps(
        {"type": task_type, "input": task_input},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def create_run(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    actor: UserId,
    purpose: str,
) -> UUID:
    run_id = connection.execute(
        insert(Run)
        .values(
            org_id=org_id,
            engagement_id=engagement_id,
            purpose=purpose,
            created_by=actor,
        )
        .returning(Run.id)
    ).scalar_one()
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="run.created",
        object_type="run",
        object_id=run_id,
        object_revision=1,
    )
    return run_id


def propose_task(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    run_id: UUID,
    actor: UserId,
    task_type: str,
    task_input: Mapping[str, object],
    reason: str,
) -> UUID:
    if task_type not in TASK_TYPES:
        raise TransitionRejected("unknown_task_type")
    task_id = connection.execute(
        insert(Task)
        .values(
            org_id=org_id,
            engagement_id=engagement_id,
            run_id=run_id,
            task_type=task_type,
            input=dict(task_input),
            input_hash=task_input_hash(task_type, task_input),
            state_reason=reason[:MAX_REASON],
            created_by=actor,
        )
        .returning(Task.id)
    ).scalar_one()
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="task.proposed",
        object_type="task",
        object_id=task_id,
        object_revision=1,
    )
    return task_id


def _move(
    connection: Connection,
    table: type[Run] | type[Task],
    kind: str,
    *,
    org_id: OrganizationId,
    actor: UserId,
    object_id: UUID,
    to: str,
    reason: str,
    expected_version: int,
    extra: Mapping[str, object] | None = None,
) -> int:
    current = connection.execute(
        select(table.state, table.version).where(table.id == object_id)
    ).one_or_none()
    failure: str | None = None
    if current is None:
        failure = f"{kind}_unavailable"
    elif current.version != expected_version:
        failure = f"stale_{kind}_version"
    else:
        try:
            with connection.begin_nested():
                connection.execute(
                    update(table)
                    .where(table.id == object_id, table.version == expected_version)
                    .values(
                        state=to,
                        state_reason=reason[:MAX_REASON],
                        version=expected_version + 1,
                        **(extra or {}),
                    )
                )
        except DBAPIError:
            failure = f"invalid_{kind}_transition:{current.state}->{to}"
    if failure is not None:
        record_event(
            connection,
            org_id=org_id,
            actor=actor,
            action=f"{kind}.transition_denied",
            object_type=kind,
            object_id=object_id,
            outcome=Outcome.DENIED,
            reason=failure,
        )
        raise TransitionRejected(failure)
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action=f"{kind}.{to}",
        object_type=kind,
        object_id=object_id,
        object_revision=expected_version + 1,
        reason=reason[:MAX_REASON],
    )
    return expected_version + 1


def move_run(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    run_id: UUID,
    to: RunState,
    reason: str,
    expected_version: int,
    scope_revision: int | None = None,
) -> int:
    return _move(
        connection,
        Run,
        "run",
        org_id=org_id,
        actor=actor,
        object_id=run_id,
        to=to.value,
        reason=reason,
        expected_version=expected_version,
        extra=None if scope_revision is None else {"scope_revision": scope_revision},
    )


def move_task(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    task_id: UUID,
    to: TaskState,
    reason: str,
    expected_version: int,
    superseded_by: UUID | None = None,
    scope_revision: int | None = None,
) -> int:
    extra: dict[str, object] = {}
    if superseded_by:
        extra["superseded_by"] = superseded_by
    if scope_revision is not None:
        extra["scope_revision"] = scope_revision
    return _move(
        connection,
        Task,
        "task",
        org_id=org_id,
        actor=actor,
        object_id=task_id,
        to=to.value,
        reason=reason,
        expected_version=expected_version,
        extra=extra or None,
    )
