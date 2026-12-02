"""Policy for tasks at the proposal and queue boundaries (the worker boundary is in
the database: see migration 0041).

A task's action is its type. Its targets are the assets its input references,
resolved in this tenant and engagement; an unknown asset denies. Each evaluation is
recorded in `task_policy_decisions` through `sentinel.record_task_decision()`, which
re-checks a floor of the policy in SQL before it records an `allow` (migration 0043).
The database refuses `queued` unless such an `allow` for the pinned scope revision and
this task version was recorded in the same transaction.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection, Row

from packages.database.approvals import (
    ApprovalRejected,
    ApprovalRejection,
    consume_approval,
    get_approval,
    request_approval,
)
from packages.database.audit import record_event
from packages.database.controls import global_stop_active
from packages.database.models import Asset, Membership, Task
from packages.database.runs import TransitionRejected, move_task
from packages.database.scope_authorization import (
    AuthorizedScope,
    ScopeDenied,
    authorized_scope,
)
from packages.domain.identity import (
    ApprovalStatus,
    MembershipRole,
    OrganizationId,
    UserId,
)
from packages.domain.policy import (
    Action,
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


APPROVAL_LIFETIME = timedelta(hours=24)


def approval_inputs(task: Row[Any]) -> dict[str, object]:
    """What an approval is bound to: this task, its type and its exact input."""
    return {
        "task_id": str(task.id),
        "task_type": task.task_type,
        "input_hash": task.input_hash,
    }


@dataclass(frozen=True)
class TaskDecision:
    state: TaskState
    outcome: Outcome
    reasons: tuple[str, ...]
    scope_revision: int | None


def _asset_ids(task_input: dict[str, object]) -> list[UUID]:
    values: list[object] = []
    # Any value present counts as a reference (an invalid one denies as unknown),
    # matching the database floor, which never ignores a non-null asset_id.
    if task_input.get("asset_id") is not None:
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


def current_role(
    connection: Connection,
    org_id: OrganizationId,
    actor: UserId,
    claimed: MembershipRole,
) -> MembershipRole:
    """The actor's role as stored now. The actor must be the transaction's user, and a
    caller cannot raise its own role."""
    session_user = connection.execute(
        text("SELECT NULLIF(current_setting('sentinel.user_id', true), '')")
    ).scalar_one()
    if session_user != str(actor):
        raise TransitionRejected("role_not_current")
    stored = connection.execute(
        select(Membership.role).where(
            Membership.org_id == org_id, Membership.user_id == actor
        )
    ).scalar_one_or_none()
    if stored is None or MembershipRole(stored) != claimed:
        raise TransitionRejected("role_not_current")
    return MembershipRole(stored)


def _evaluate(
    connection: Connection,
    *,
    org_id: OrganizationId,
    role: MembershipRole,
    task: Row[Any],
    approved: bool = False,
) -> tuple[Decision, list[str], AuthorizedScope | None]:
    engagement_id = task.engagement_id
    extra: list[str] = []
    scope: ScopeContext | None = None
    authorized: AuthorizedScope | None = None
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
            approved=approved,
        ),
        scope,
        global_stop=global_stop_active(connection),
    )
    return decision, extra, authorized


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
    # The database re-checks a floor of the policy for an allow (migration 0043) and
    # records the decision; the runtime role cannot insert decisions itself.
    del actor  # Recorded from the tenant transaction's user, not from the caller.
    connection.execute(
        text(
            "SELECT sentinel.record_task_decision("
            ":task, :version, :stage, :outcome, :reasons, :policy, :revision)"
        ),
        {
            "task": task.id,
            "version": task_version,
            "stage": stage,
            "outcome": outcome.value,
            "reasons": list(reasons),
            "policy": policy_version,
            "revision": scope_revision if outcome is Outcome.ALLOW else None,
        },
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
    role = current_role(connection, org_id, actor, role)
    task = cast(
        "Row[Any] | None",
        connection.execute(
            select(
                Task.id,
                Task.org_id,
                Task.engagement_id,
                Task.task_type,
                Task.input,
                Task.input_hash,
                Task.state,
                Task.version,
                Task.approval_id,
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
    decision, extra, authorized = _evaluate(
        connection, org_id=org_id, role=role, task=task
    )
    revision = authorized.revision if authorized else None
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
        target = TaskState.FAILED_FINAL  # A retry never waits for a new approval.
    approval_id = None
    if target is TaskState.AWAITING_APPROVAL:
        assert authorized is not None
        approval_id = request_approval(
            connection,
            org_id=org_id,
            requester=actor,
            scope=authorized,
            action=Action(task.task_type),
            inputs=approval_inputs(task),
            summary=f"{task.task_type} task {task.id}",
            lifetime=APPROVAL_LIFETIME,
            idempotency_key=f"task:{task.id}:{version}",
            task_id=task.id,
        ).id
    reason = (
        (f"policy {outcome.value}: " + ", ".join(reasons))[:500]
        if reasons
        else f"policy {outcome.value}"
    )
    if approval_id is not None:
        # Only this definer function may set tasks.approval_id, as part of this
        # transition and only with an approval requested for this task (0045).
        connection.execute(
            text(
                "SELECT sentinel.await_task_approval("
                ":task, :approval, :version, :revision, :reason)"
            ),
            {
                "task": task.id,
                "approval": approval_id,
                "version": version,
                "revision": revision,
                "reason": reason,
            },
        )
        record_event(
            connection,
            org_id=org_id,
            actor=actor,
            action=f"task.{TaskState.AWAITING_APPROVAL.value}",
            object_type="task",
            object_id=task.id,
            object_revision=version + 1,
        )
        return TaskDecision(target, outcome, reasons, revision)
    move_task(
        connection,
        org_id=org_id,
        actor=actor,
        task_id=task_id,
        to=target,
        reason=reason,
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


def resume_after_approval(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    role: MembershipRole,
    task_id: UUID,
) -> TaskDecision:
    """Approval boundary. Re-evaluates policy and consumes the task's approval only if
    the exact input and the scope revision in force still match what was approved.

    Pending: no change. Rejected: rejected. Expired: expired. Granted but the scope,
    stop state or input changed: blocked or rejected, and the approval stays unused.
    """
    role = current_role(connection, org_id, actor, role)
    task = cast(
        "Row[Any] | None",
        connection.execute(
            select(
                Task.id,
                Task.org_id,
                Task.engagement_id,
                Task.task_type,
                Task.input,
                Task.input_hash,
                Task.state,
                Task.version,
                Task.approval_id,
            )
            .where(Task.id == task_id)
            .with_for_update()
        ).one_or_none(),
    )
    if task is None:
        raise TransitionRejected("task_unavailable")
    if task.state != TaskState.AWAITING_APPROVAL or task.approval_id is None:
        raise TransitionRejected(f"not_awaiting_approval:{task.state}")
    approval = get_approval(connection, task.approval_id)
    if approval is None:
        raise TransitionRejected("approval_unavailable")
    now = connection.execute(select(func.now())).scalar_one()

    def move(to: TaskState, reason: str, revision: int | None = None) -> TaskDecision:
        move_task(
            connection,
            org_id=org_id,
            actor=actor,
            task_id=task_id,
            to=to,
            reason=reason[:500],
            expected_version=task.version,
            scope_revision=revision,
        )
        outcome = Outcome.ALLOW if to is TaskState.QUEUED else Outcome.DENY
        return TaskDecision(to, outcome, (reason,), revision)

    if approval.status is ApprovalStatus.PENDING:
        if approval.expires_at <= now:
            return move(TaskState.EXPIRED, ApprovalRejection.EXPIRED.value)
        return TaskDecision(
            TaskState.AWAITING_APPROVAL,
            Outcome.REQUIRE_APPROVAL,
            ("approval_pending",),
            None,
        )
    if approval.status is ApprovalStatus.REJECTED:
        return move(TaskState.REJECTED, "approval_rejected")
    if approval.status is not ApprovalStatus.GRANTED:
        return move(TaskState.REJECTED, ApprovalRejection.REPLAYED.value)
    if approval.expires_at <= now:
        return move(TaskState.EXPIRED, ApprovalRejection.EXPIRED.value)
    if approval.requested_by != actor:
        raise TransitionRejected(ApprovalRejection.WRONG_REQUESTER.value)

    decision, extra, authorized = _evaluate(
        connection, org_id=org_id, role=role, task=task, approved=True
    )
    reasons = tuple([reason.value for reason in decision.reasons] + extra)
    allowed = decision.outcome is Outcome.ALLOW and not extra and authorized is not None
    if allowed:
        assert authorized is not None
        try:
            consume_approval(
                connection,
                approval_id=approval.id,
                actor=actor,
                action=Action(task.task_type),
                inputs=approval_inputs(task),
                scope=authorized,
            )
        except ApprovalRejected as rejected:
            allowed, reasons = False, (rejected.reason.value,)
    _record(
        connection,
        task=task,
        task_version=task.version,
        stage="queue",
        outcome=Outcome.ALLOW if allowed else Outcome.DENY,
        reasons=reasons,
        policy_version=decision.policy_version,
        scope_revision=authorized.revision if authorized else None,
        actor=actor,
    )
    if allowed:
        assert authorized is not None
        return move(TaskState.QUEUED, "approved and rechecked", authorized.revision)
    if set(decision.reasons) & PERMANENT or reasons == (
        ApprovalRejection.INPUT_CHANGED.value,
    ):
        return move(
            TaskState.REJECTED, "policy deny after approval: " + ", ".join(reasons)
        )
    return move(TaskState.BLOCKED, "policy deny after approval: " + ", ".join(reasons))
