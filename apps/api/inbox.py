"""The signed-in member's to-do list: work waiting on a decision their role can make.

Computed on each request from the records themselves, so nothing is stored, nothing
goes stale and nothing leaves the server. Each kind is counted only for roles that
may act on it, and row-level security keeps it to the caller's organization. Counts
and engagement names only: no finding text or evidence.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.models import (
    Approval,
    Asset,
    DeletionRequest,
    Engagement,
    Finding,
    MethodologyCheck,
    ScopeRevision,
)
from packages.domain.permissions import Permission, permits


class InboxItem(BaseModel):
    kind: str
    count: int
    engagement_id: UUID | None
    engagement_name: str | None


class Inbox(BaseModel):
    total: int
    items: list[InboxItem]


def _per_engagement(
    connection: Connection, kind: str, model: Any, *conditions: Any
) -> list[InboxItem]:
    # Only leads may read engagement rows, so the name is joined where visible and
    # left empty otherwise; the count never depends on it. Closed engagements drop
    # out for every role through closed_engagement_ids() (0081).
    closed = select(
        func.sentinel.closed_engagement_ids().column_valued("closed_engagement")
    )
    rows = connection.execute(
        select(model.engagement_id, Engagement.name, func.count())
        .select_from(model)
        .outerjoin(Engagement, Engagement.id == model.engagement_id)
        .where(model.engagement_id.not_in(closed), *conditions)
        .group_by(model.engagement_id, Engagement.name)
        .order_by(Engagement.name, model.engagement_id)
    )
    return [
        InboxItem(kind=kind, count=int(count), engagement_id=id_, engagement_name=name)
        for id_, name, count in rows
    ]


def inbox_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/inbox")
    def inbox(request: Request, response: Response, org_id: OrgHeader) -> Inbox:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ORGANIZATION
        ) as (connection, access, principal):
            role = access.role
            items: list[InboxItem] = []
            if permits(role, Permission.DECIDE_APPROVAL):
                items += _per_engagement(
                    connection,
                    "approval",
                    Approval,
                    Approval.status == "pending",
                    Approval.expires_at > datetime.now(UTC),
                    # A requester cannot decide their own request.
                    Approval.requested_by != principal.id,
                )
            if permits(role, Permission.DECIDE_SCOPE):
                items += _per_engagement(
                    connection,
                    "scope_draft",
                    ScopeRevision,
                    ScopeRevision.status == "draft",
                )
            if permits(role, Permission.REVIEW_FINDINGS):
                items += _per_engagement(
                    connection, "finding_review", Finding, Finding.status == "candidate"
                )
            if permits(role, Permission.APPROVE_NOT_APPLICABLE):
                items += _per_engagement(
                    connection,
                    "not_applicable",
                    MethodologyCheck,
                    MethodologyCheck.status == "not_applicable",
                    MethodologyCheck.na_approved_by.is_(None),
                )
            if permits(role, Permission.REVIEW_SCOPE):
                items += _per_engagement(
                    connection,
                    "scope_review",
                    Asset,
                    Asset.scope_status != "in_scope",
                    Asset.scope_review == "pending",
                )
            if permits(role, Permission.DECIDE_DELETION):
                waiting = connection.scalar(
                    select(func.count())
                    .select_from(DeletionRequest)
                    .where(DeletionRequest.decision.is_(None))
                )
                if waiting:
                    items.append(
                        InboxItem(
                            kind="deletion",
                            count=int(waiting),
                            engagement_id=None,
                            engagement_name=None,
                        )
                    )
        return Inbox(total=sum(item.count for item in items), items=items)

    return router
