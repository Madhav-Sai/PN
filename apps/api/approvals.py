"""Human decisions on pending action approvals, and the reviewer's inbox.

`GET /v1/approvals` lists the approvals a reviewer may see (pending first, soonest
expiry first), each with the exact scope revision it binds (rules, window,
authorization reference), the engagement, the input summary and hash, whether it
has expired by the database clock, and any decision reason. There is no bulk
decision: every approval is decided on its own, with a reason.
"""

from datetime import datetime
from typing import Annotated, Any, Literal, Unpack

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import Select, case, func, select, true
from sqlalchemy.engine import Engine, Row

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.approvals import decide_approval, get_approval
from packages.database.audit import record_event
from packages.database.models import Approval
from packages.domain.identity import (
    ApprovalId,
    ApprovalStatus,
    EngagementId,
    ScopeRevisionId,
    UserId,
)
from packages.domain.permissions import Permission


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["grant", "reject"]
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class ApprovalSummary(BaseModel):
    id: ApprovalId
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


class ApprovalScope(BaseModel):
    revision: int
    status: str
    targets: list[str]
    exclusions: list[str]
    allowed_activities: list[str]
    authorization_reference: str | None
    starts_at: datetime
    expires_at: datetime


class InboxItem(ApprovalSummary):
    engagement_name: str
    scope: ApprovalScope
    expired: bool
    """True when the database clock is past expires_at (a pending one cannot be decided)."""


MAX_INBOX = 200


def _strings(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _inbox_query() -> Select[Unpack[tuple[Any, ...]]]:
    # Row security limits which approvals are listed; the definer function adds the
    # scope and engagement each one names (migration 0053) without widening any read.
    context = (
        func.sentinel.approval_context(Approval.id)
        .table_valued(
            "engagement_name",
            "scope_revision",
            "scope_status",
            "scope_rules",
            "scope_starts_at",
            "scope_expires_at",
        )
        .lateral("context")
    )
    return select(
        Approval.id,
        Approval.engagement_id,
        Approval.scope_revision_id,
        Approval.action,
        Approval.input_hash,
        Approval.input_summary,
        Approval.requested_by,
        Approval.requested_at,
        Approval.expires_at,
        Approval.status,
        Approval.decided_by,
        Approval.decided_at,
        Approval.reason,
        Approval.consumed_at,
        context.c.engagement_name,
        context.c.scope_revision,
        context.c.scope_status,
        context.c.scope_rules,
        context.c.scope_starts_at,
        context.c.scope_expires_at,
        (func.now() >= Approval.expires_at).label("expired"),
    ).join(context, true())


def _inbox_item(row: Row[Any]) -> InboxItem:
    rules = row.scope_rules if isinstance(row.scope_rules, dict) else {}
    reference = rules.get("authorization_reference")
    return InboxItem(
        id=row.id,
        engagement_id=row.engagement_id,
        scope_revision_id=row.scope_revision_id,
        action=row.action,
        input_hash=row.input_hash,
        input_summary=row.input_summary,
        requested_by=row.requested_by,
        requested_at=row.requested_at,
        expires_at=row.expires_at,
        status=row.status,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        reason=row.reason,
        consumed_at=row.consumed_at,
        engagement_name=row.engagement_name,
        expired=bool(row.expired),
        scope=ApprovalScope(
            revision=row.scope_revision,
            status=row.scope_status,
            targets=_strings(rules.get("targets")),
            exclusions=_strings(rules.get("exclusions")),
            allowed_activities=_strings(rules.get("allowed_activities")),
            authorization_reference=None if reference is None else str(reference),
            starts_at=row.scope_starts_at,
            expires_at=row.scope_expires_at,
        ),
    )


def approvals_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/approvals")
    def inbox(
        request: Request,
        response: Response,
        org_id: OrgHeader,
        status: ApprovalStatus | None = None,
        engagement_id: Annotated[EngagementId | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_INBOX)] = 100,
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    ) -> list[InboxItem]:
        """Decidable requests first (soonest expiry first), then expired, then decided.

        Approvals stay "pending" after expiry, so expiry is judged here by the database
        clock; otherwise expired requests would sort first and push live ones out.
        """
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.DECIDE_APPROVAL
        ) as (connection, _, _):
            query = _inbox_query()
            if status is not None:
                query = query.where(Approval.status == status)
            if engagement_id is not None:
                query = query.where(Approval.engagement_id == engagement_id)
            pending = Approval.status == ApprovalStatus.PENDING
            live = func.now() < Approval.expires_at
            bucket = case((pending & live, 0), (pending, 1), else_=2)
            # Soonest expiry first while decidable; most recent first afterwards.
            soonest = case((pending & live, Approval.expires_at))
            rows = connection.execute(
                query.order_by(
                    bucket,
                    soonest.asc(),
                    Approval.expires_at.desc(),
                    Approval.requested_at.desc(),
                    Approval.id,
                )
                .limit(limit)
                .offset(offset)
            ).all()
            return [_inbox_item(row) for row in rows]

    @router.get("/v1/approvals/{approval_id}")
    def one(
        request: Request,
        response: Response,
        approval_id: ApprovalId,
        org_id: OrgHeader,
    ) -> InboxItem:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.DECIDE_APPROVAL
        ) as (connection, _, _):
            row = connection.execute(
                _inbox_query().where(Approval.id == approval_id)
            ).one_or_none()
            if row is None:
                raise HTTPException(
                    404, "approval unavailable", headers=PRIVATE_HEADERS
                )
            return _inbox_item(row)

    @router.post("/v1/approvals/{approval_id}/decision")
    def decide(
        request: Request,
        response: Response,
        approval_id: ApprovalId,
        body: DecisionInput,
        org_id: OrgHeader,
    ) -> ApprovalSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.DECIDE_APPROVAL,
            csrf_origin=origin,
        ) as (connection, access, principal):
            current = get_approval(connection, approval_id)
            if current is None:
                raise HTTPException(
                    404, "approval unavailable", headers=PRIVATE_HEADERS
                )
            if current.requested_by == principal.id:
                raise HTTPException(
                    403,
                    "a requester cannot decide their own approval",
                    headers=PRIVATE_HEADERS,
                )
            decided = decide_approval(
                connection,
                approval_id=approval_id,
                decider=principal.id,
                grant=body.decision == "grant",
                reason=body.reason,
            )
            if decided is None:
                expired = connection.execute(
                    select(func.now() >= current.expires_at)
                ).scalar_one()
                raise HTTPException(
                    409,
                    "approval has expired"
                    if expired and current.status is ApprovalStatus.PENDING
                    else "approval was already decided",
                    headers=PRIVATE_HEADERS,
                )
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action=f"approval.{decided.status.value}",
                object_type="approval",
                object_id=approval_id,
            )
            return ApprovalSummary.model_validate(decided, from_attributes=True)

    return router
