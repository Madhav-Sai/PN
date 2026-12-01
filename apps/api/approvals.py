"""Human decisions on pending action approvals."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.approvals import decide_approval, get_approval
from packages.database.audit import record_event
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


def approvals_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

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
