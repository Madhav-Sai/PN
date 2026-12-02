"""One-time approvals bound to an exact action input, scope revision, requester and expiry."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, RowMapping

from packages.database.audit import record_event
from packages.database.models import Approval
from packages.database.scope_authorization import (
    AuthorizedScope,
    ScopeDenial,
    ScopeDenied,
    authorized_scope,
)
from packages.domain.identity import (
    ApprovalId,
    ApprovalStatus,
    EngagementId,
    OrganizationId,
    ScopeRevisionId,
    UserId,
)
from packages.domain.policy import Action

MAX_LIFETIME = timedelta(days=7)


class ApprovalRejection(StrEnum):
    UNAVAILABLE = "approval_unavailable"
    NOT_GRANTED = "approval_not_granted"
    REPLAYED = "approval_already_used"
    EXPIRED = "approval_expired"
    WRONG_REQUESTER = "approval_wrong_requester"
    ACTION_CHANGED = "approval_action_changed"
    INPUT_CHANGED = "approval_input_changed"
    STALE_SCOPE = "approval_stale_scope"
    STOPPED = "approval_engagement_stopped"


class ApprovalRejected(Exception):
    def __init__(self, reason: ApprovalRejection) -> None:
        super().__init__(reason.value)
        self.reason = reason


class ApprovalConflict(Exception):
    """The same idempotency key was reused for a different request."""


def input_hash(action: Action, inputs: Mapping[str, object]) -> str:
    """Hash a canonical JSON form so any change to the action or its input is detected."""
    canonical = json.dumps(
        {"action": action.value, "inputs": inputs},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApprovalRecord:
    id: ApprovalId
    org_id: OrganizationId
    engagement_id: EngagementId
    scope_revision_id: ScopeRevisionId
    action: str
    input_hash: str
    input_summary: str
    requested_by: UserId
    requested_at: datetime
    expires_at: datetime
    status: ApprovalStatus
    decided_by: UserId | None
    decided_at: datetime | None
    reason: str | None
    consumed_at: datetime | None


FIELDS = tuple(getattr(Approval, name) for name in ApprovalRecord.__dataclass_fields__)


def _record(row: RowMapping | None) -> ApprovalRecord | None:
    return ApprovalRecord(**row) if row is not None else None


def request_approval(
    connection: Connection,
    *,
    org_id: OrganizationId,
    requester: UserId,
    scope: AuthorizedScope,
    action: Action,
    inputs: Mapping[str, object],
    summary: str,
    lifetime: timedelta,
    idempotency_key: str,
    task_id: UUID | None = None,
) -> ApprovalRecord:
    """Record a pending request. Expiry never outlives the scope or MAX_LIFETIME.
    A task approval names its task (`task_id`), which the database binds."""
    if not timedelta(0) < lifetime <= MAX_LIFETIME:
        raise ValueError("approval lifetime must be positive and at most 7 days")
    # Recheck at the boundary: a stop or newer scope since the caller loaded it wins.
    current = authorized_scope(connection, scope.engagement_id, lock=True)
    if current.scope_revision_id != scope.scope_revision_id:
        raise ApprovalRejected(ApprovalRejection.STALE_SCOPE)
    digest = input_hash(action, inputs)
    now = connection.execute(select(func.now())).scalar_one()
    expires_at = min(now + lifetime, scope.expires_at)
    row = (
        connection.execute(
            insert(Approval)
            .values(
                org_id=org_id,
                engagement_id=scope.engagement_id,
                scope_revision_id=scope.scope_revision_id,
                action=action.value,
                input_hash=digest,
                input_summary=summary,
                requested_by=requester,
                expires_at=expires_at,
                idempotency_key=idempotency_key,
                task_id=task_id,
            )
            .on_conflict_do_nothing(constraint="uq_approval_request_key")
            .returning(*FIELDS)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        existing = _record(
            connection.execute(
                select(*FIELDS).where(
                    Approval.org_id == org_id,
                    Approval.requested_by == requester,
                    Approval.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .one()
        )
        assert existing is not None
        if (
            existing.input_hash != digest
            or existing.scope_revision_id != scope.scope_revision_id
            or existing.input_summary != summary
        ):
            raise ApprovalConflict
        return existing
    record = _record(row)
    assert record is not None
    record_event(
        connection,
        org_id=org_id,
        actor=requester,
        action="approval.requested",
        object_type="approval",
        object_id=record.id,
    )
    return record


def get_approval(
    connection: Connection, approval_id: ApprovalId
) -> ApprovalRecord | None:
    return _record(
        connection.execute(select(*FIELDS).where(Approval.id == approval_id))
        .mappings()
        .one_or_none()
    )


def decide_approval(
    connection: Connection,
    *,
    approval_id: ApprovalId,
    decider: UserId,
    grant: bool,
    reason: str,
) -> ApprovalRecord | None:
    """Grant or reject a pending request. Returns None when this decider may not decide it."""
    return _record(
        connection.execute(
            update(Approval)
            .where(
                Approval.id == approval_id,
                Approval.status == ApprovalStatus.PENDING,
                Approval.requested_by != decider,
                Approval.expires_at > func.now(),
            )
            .values(
                status=ApprovalStatus.GRANTED if grant else ApprovalStatus.REJECTED,
                decided_by=decider,
                decided_at=func.now(),
                reason=reason,
            )
            .returning(*FIELDS)
        )
        .mappings()
        .one_or_none()
    )


def consume_approval(
    connection: Connection,
    *,
    approval_id: ApprovalId,
    actor: UserId,
    action: Action,
    inputs: Mapping[str, object],
    scope: AuthorizedScope,
) -> ApprovalRecord:
    """Use a granted approval exactly once, for exactly the approved input and scope.

    The conditional update is atomic, so concurrent attempts cannot both succeed.
    """
    digest = input_hash(action, inputs)
    denial: ScopeDenial | None = None
    try:
        current = authorized_scope(connection, scope.engagement_id, lock=True)
    except ScopeDenied as denied:
        denial = denied.reason
    row = None
    if denial is None and current.scope_revision_id == scope.scope_revision_id:
        row = (
            connection.execute(
                update(Approval)
                .where(
                    Approval.id == approval_id,
                    Approval.status == ApprovalStatus.GRANTED,
                    Approval.requested_by == actor,
                    Approval.action == action.value,
                    Approval.input_hash == digest,
                    Approval.engagement_id == scope.engagement_id,
                    Approval.scope_revision_id == scope.scope_revision_id,
                    Approval.expires_at > func.now(),
                )
                .values(status=ApprovalStatus.CONSUMED, consumed_at=func.now())
                .returning(*FIELDS)
            )
            .mappings()
            .one_or_none()
        )
    if row is not None:
        record = _record(row)
        assert record is not None
        record_event(
            connection,
            org_id=record.org_id,
            actor=actor,
            action="approval.consumed",
            object_type="approval",
            object_id=record.id,
        )
        return record

    existing = get_approval(connection, approval_id)
    if existing is None:
        raise ApprovalRejected(ApprovalRejection.UNAVAILABLE)
    if existing.status is ApprovalStatus.CONSUMED:
        raise ApprovalRejected(ApprovalRejection.REPLAYED)
    if existing.status is not ApprovalStatus.GRANTED:
        raise ApprovalRejected(ApprovalRejection.NOT_GRANTED)
    if existing.requested_by != actor:
        raise ApprovalRejected(ApprovalRejection.WRONG_REQUESTER)
    if existing.action != action.value:
        raise ApprovalRejected(ApprovalRejection.ACTION_CHANGED)
    if existing.input_hash != digest:
        raise ApprovalRejected(ApprovalRejection.INPUT_CHANGED)
    if denial in {ScopeDenial.ENGAGEMENT_STOPPED, ScopeDenial.GLOBAL_STOP}:
        raise ApprovalRejected(ApprovalRejection.STOPPED)
    if (
        denial is not None
        or existing.engagement_id != scope.engagement_id
        or existing.scope_revision_id != scope.scope_revision_id
        or current.scope_revision_id != scope.scope_revision_id
    ):
        raise ApprovalRejected(ApprovalRejection.STALE_SCOPE)
    raise ApprovalRejected(ApprovalRejection.EXPIRED)
