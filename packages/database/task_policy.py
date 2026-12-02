"""Policy for tasks at the proposal and queue boundaries (the worker boundary is in
the database: see migration 0041).

A task's action is its type. Its targets are the assets its input references,
resolved in this tenant and engagement; an unknown asset denies. Each evaluation is
recorded in `task_policy_decisions`, and the database refuses `queued` unless an
`allow` decision for the pinned scope revision was recorded in the same transaction.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection, Row

from packages.database.controls import global_stop_active
from packages.database.models import Asset, Task, TaskPolicyDecision
from packages.database.runs import TransitionRejected, move_task
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.domain.identity import MembershipRole, OrganizationId, UserId
from packages.domain.policy import (
    Decision,
    Outcome,
    PolicyRequest,
    Reason,
    ScopeContext,
    evaluate,
)
from packages.domain.runs import TaskState

# Denials that no later change of scope, stop or role can lift.
PERMANENT = frozenset(
    {
        Reason.UNKNOWN_ACTION,
        Reason.NEVER_EXECUTABLE,
        Reason.ALWAYS_DENIED,
        Reason.NOT_ENABLED,
        Reason.TENANT_MISMATCH,
    }
)


@dataclass(frozen=True)
class TaskDecision:
    state: TaskState
    outcome: Outcome
    reasons: tuple[str, ...]
    scope_revision: int | None


def _asset_ids(task_input: dict[str, object]) -> list[UUID]:
    values: list[object] = []
    if task_input.get("asset_id"):
        values.append(task_input["asset_id"])
    listed = task_input.get("asset_ids")
    if isinstance(listed, list):
        values.extend(listed)
    ids = []
    for value in values:
        try:
            ids.append(UUID(str(value)))
        except ValueError:
            ids.append(UUID(int=0))  # Never matches: denied as an unknown asset.
    return ids


def _evaluate(
    connection: Connection,
    *,
    org_id: OrganizationId,
    role: MembershipRole,
    task: Row[Any],
) -> tuple[Decision, list[str], int | None]:
    engagement_id = task.engagement_id
    extra: list[str] = []
    scope: ScopeContext | None = None
    try:
        authorized = authorized_scope(connection, engagement_id, lock=True)
    except ScopeDenied as denied:
        extra.append(denied.reason.value)
    else:
        scope = ScopeContext.from_snapshot(
            org_id, engagement_id, authorized.revision, authorized.rules
        )
    wanted = _asset_ids(task.input)
    found = dict(
        connection.execute(
            select(Asset.id, Asset.canonical_identifier).where(
                Asset.id.in_(wanted), Asset.engagement_id == engagement_id
            )
        ).all()
    )
    if len(found) != len(set(wanted)):
        extra.append("unknown_asset")
    decision = evaluate(
        PolicyRequest(
            action=task.task_type,
            actor_org_id=org_id,
            actor_role=role,
            engagement_org_id=task.org_id,
            engagement_id=engagement_id,
            targets=tuple(sorted(found.values())),
        ),
        scope,
        global_stop=global_stop_active(connection),
    )
    return decision, extra, scope.revision if scope else None


def _record(
    connection: Connection,
    *,
    task: Row[Any],
    task_version: int,
    stage: str,
    outcome: Outcome,
    reasons: Iterable[str],
    policy_version: str,
    scope_revision: int | None,
    actor: UserId,
) -> None:
    connection.execute(
        insert(TaskPolicyDecision).values(
            org_id=task.org_id,
            engagement_id=task.engagement_id,
            task_id=task.id,
            task_version=task_version,
            stage=stage,
            outcome=outcome.value,
            reasons=list(reasons),
            policy_version=policy_version,
            scope_revision=scope_revision if outcome is Outcome.ALLOW else None,
            decided_by=actor,
        )
    )


def _decide(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    role: MembershipRole,
    task_id: UUID,
    allowed_from: frozenset[TaskState],
    stage: str,
) -> TaskDecision:
    task = cast(
        "Row[Any] | None",
        connection.execute(
            select(
                Task.id,
                Task.org_id,
                Task.engagement_id,
                Task.task_type,
                Task.input,
                Task.state,
                Task.version,
            )
            .where(Task.id == task_id)
            .with_for_update()
        ).one_or_none(),
    )
    if task is None:
        raise TransitionRejected("task_unavailable")
    if task.state not in allowed_from:
        raise TransitionRejected(f"policy_not_applicable:{task.state}")
    version = task.version
    if task.state in (TaskState.PROPOSED, TaskState.BLOCKED):
        version = move_task(
            connection,
            org_id=org_id,
            actor=actor,
            task_id=task_id,
            to=TaskState.POLICY_CHECK,
            reason=f"{stage} policy check",
            expected_version=version,
        )
    decision, extra, revision = _evaluate(
        connection, org_id=org_id, role=role, task=task
    )
    outcome = Outcome.DENY if extra else decision.outcome
    reasons = tuple([reason.value for reason in decision.reasons] + extra)
    if outcome is Outcome.ALLOW:
        target = TaskState.QUEUED
    elif outcome is Outcome.REQUIRE_APPROVAL:
        target = TaskState.AWAITING_APPROVAL
    elif set(decision.reasons) & PERMANENT and task.state != TaskState.FAILED_RETRYABLE:
        target = TaskState.REJECTED
    elif task.state == TaskState.FAILED_RETRYABLE:
        target = TaskState.FAILED_FINAL
    else:
        target = TaskState.BLOCKED
    _record(
        connection,
        task=task,
        task_version=version,
        stage=stage,
        outcome=outcome,
        reasons=reasons,
        policy_version=decision.policy_version,
        scope_revision=revision,
        actor=actor,
    )
    if (
        target is TaskState.AWAITING_APPROVAL
        and task.state == TaskState.FAILED_RETRYABLE
    ):
        target = TaskState.FAILED_FINAL  # Approval flow for retries arrives in M5-09.
    move_task(
        connection,
        org_id=org_id,
        actor=actor,
        task_id=task_id,
        to=target,
        reason=(f"policy {outcome.value}: " + ", ".join(reasons))[:500]
        if reasons
        else f"policy {outcome.value}",
        expected_version=version,
        scope_revision=revision if target is TaskState.QUEUED else None,
    )
    return TaskDecision(target, outcome, reasons, revision)


def check_task_policy(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    role: MembershipRole,
    task_id: UUID,
) -> TaskDecision:
    """Proposal boundary: proposed or blocked -> policy_check -> queued / awaiting
    approval / blocked / rejected."""
    return _decide(
        connection,
        org_id=org_id,
        actor=actor,
        role=role,
        task_id=task_id,
        allowed_from=frozenset({TaskState.PROPOSED, TaskState.BLOCKED}),
        stage="proposal",
    )


def requeue_task(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    role: MembershipRole,
    task_id: UUID,
) -> TaskDecision:
    """Queue boundary for retries: policy is evaluated again before a failed_retryable
    task returns to the queue; a denial ends it as failed_final."""
    return _decide(
        connection,
        org_id=org_id,
        actor=actor,
        role=role,
        task_id=task_id,
        allowed_from=frozenset({TaskState.FAILED_RETRYABLE}),
        stage="queue",
    )
