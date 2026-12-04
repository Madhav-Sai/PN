"""Retention policy, legal holds and two-person engagement deletion (M7-09).

The lead asks to delete their own closed engagement; an organization owner (never
the requester) approves or rejects; the operator's purge job executes approved
requests after a cooling-off period. Owners act on requests and holds by
engagement ID: their role grants no access to engagement content.
Every decision is made by the database's definer functions (migration 0060), which
recheck role, state and holds; this module maps their refusals to HTTP.
"""

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore, Principal
from packages.database.audit import record_event
from packages.database.models import DeletionRequest, LegalHold, Organization
from packages.database.tenant import TenantMembership
from packages.domain.identity import OrganizationId
from packages.domain.permissions import Permission

type Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
# Refusals the definer functions raise, by message.
REFUSALS = {
    "not_permitted": 403,
    "requester_cannot_decide": 403,
    "engagement_not_found": 404,
    "legal_hold_not_found": 404,
    "deletion_request_not_found": 404,
    "engagement_not_closed": 409,
    "legal_hold_active": 409,
    "legal_hold_exists": 409,
    "deletion_already_requested": 409,
    "deletion_already_decided": 409,
}


class ReasonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    reason: Reason


class HoldInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engagement_id: UUID
    reason: Reason


class RetentionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # None keeps closed engagements until deleted on request.
    retention_days: Annotated[int, Field(strict=True, ge=1, le=3650)] | None


class DeletionRequestOut(BaseModel):
    id: UUID
    engagement_id: UUID
    requested_by: UUID
    reason: str
    requested_at: datetime
    decision: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    decision_reason: str | None
    executed_at: datetime | None
    tombstone: dict[str, object] | None


class LegalHoldOut(BaseModel):
    id: UUID
    engagement_id: UUID
    placed_by: UUID
    reason: str
    placed_at: datetime
    released_by: UUID | None
    released_at: datetime | None
    release_reason: str | None


class RetentionOut(BaseModel):
    retention_days: int | None


def _call(connection: Connection, sql: str, values: dict[str, object]) -> object:
    try:
        with connection.begin_nested():
            return connection.execute(text(sql), values).scalar()
    except DBAPIError as error:
        message = str(getattr(error, "orig", error)).split("\n")[0].strip()
        status = REFUSALS.get(message)
        if status is None:
            raise
        raise HTTPException(
            status,
            {"detail": message.replace("_", " "), "code": message},
            headers=PRIVATE_HEADERS,
        ) from None


def _request(connection: Connection, request_id: UUID) -> DeletionRequestOut:
    row = connection.execute(
        select(DeletionRequest).where(DeletionRequest.id == request_id)
    ).one()
    return DeletionRequestOut.model_validate(row._mapping)


def retention_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    def access(
        request: Request,
        org_id: OrganizationId,
        permission: Permission,
        write: bool,
    ) -> AbstractContextManager[tuple[Connection, TenantMembership, Principal]]:
        return organization_access(
            request,
            store,
            engine,
            org_id,
            permission,
            csrf_origin=origin if write else None,
        )

    @router.post("/v1/engagements/{engagement_id}/deletion-requests", status_code=201)
    def request_deletion(
        request: Request,
        response: Response,
        engagement_id: UUID,
        body: ReasonInput,
        org_id: OrgHeader,
    ) -> DeletionRequestOut:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.REQUEST_DELETION, True) as (
            connection,
            tenant,
            principal,
        ):
            created = _call(
                connection,
                "SELECT sentinel.request_deletion(:engagement, :reason)",
                {"engagement": engagement_id, "reason": body.reason},
            )
            assert isinstance(created, UUID)
            record_event(
                connection,
                org_id=tenant.org_id,
                actor=principal.id,
                action="engagement.deletion_requested",
                object_type="deletion_request",
                object_id=created,
                reason=body.reason,
            )
            return _request(connection, created)

    @router.get("/v1/deletion-requests")
    def list_requests(
        request: Request, response: Response, org_id: OrgHeader
    ) -> list[DeletionRequestOut]:
        """Owners see every request in the organization; leads see their own."""
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.READ_DELETION_REQUESTS, False) as (
            connection,
            _,
            __,
        ):
            rows = connection.execute(
                select(DeletionRequest)
                .order_by(DeletionRequest.requested_at.desc())
                .limit(200)
            ).all()
            return [DeletionRequestOut.model_validate(r._mapping) for r in rows]

    @router.post("/v1/deletion-requests/{request_id}/decision")
    def decide(
        request: Request,
        response: Response,
        request_id: UUID,
        body: Decision,
        org_id: OrgHeader,
    ) -> DeletionRequestOut:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.DECIDE_DELETION, True) as (
            connection,
            tenant,
            principal,
        ):
            _call(
                connection,
                "SELECT sentinel.decide_deletion(:request, :approve, :reason)",
                {
                    "request": request_id,
                    "approve": body.decision == "approve",
                    "reason": body.reason,
                },
            )
            record_event(
                connection,
                org_id=tenant.org_id,
                actor=principal.id,
                action="engagement.deletion_approved"
                if body.decision == "approve"
                else "engagement.deletion_rejected",
                object_type="deletion_request",
                object_id=request_id,
                reason=body.reason,
            )
            return _request(connection, request_id)

    @router.post("/v1/deletion-requests/{request_id}/cancel")
    def cancel(
        request: Request,
        response: Response,
        request_id: UUID,
        body: ReasonInput,
        org_id: OrgHeader,
    ) -> DeletionRequestOut:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.READ_DELETION_REQUESTS, True) as (
            connection,
            tenant,
            principal,
        ):
            _call(
                connection,
                "SELECT sentinel.cancel_deletion(:request, :reason)",
                {"request": request_id, "reason": body.reason},
            )
            record_event(
                connection,
                org_id=tenant.org_id,
                actor=principal.id,
                action="engagement.deletion_cancelled",
                object_type="deletion_request",
                object_id=request_id,
                reason=body.reason,
            )
            return _request(connection, request_id)

    @router.get("/v1/legal-holds")
    def list_holds(
        request: Request, response: Response, org_id: OrgHeader
    ) -> list[LegalHoldOut]:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.MANAGE_LEGAL_HOLDS, False) as (
            connection,
            _,
            __,
        ):
            rows = connection.execute(
                select(LegalHold).order_by(LegalHold.placed_at.desc()).limit(200)
            ).all()
            return [LegalHoldOut.model_validate(r._mapping) for r in rows]

    @router.post("/v1/legal-holds", status_code=201)
    def place_hold(
        request: Request, response: Response, body: HoldInput, org_id: OrgHeader
    ) -> LegalHoldOut:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.MANAGE_LEGAL_HOLDS, True) as (
            connection,
            tenant,
            principal,
        ):
            hold = _call(
                connection,
                "SELECT sentinel.place_legal_hold(:engagement, :reason)",
                {"engagement": body.engagement_id, "reason": body.reason},
            )
            assert isinstance(hold, UUID)
            record_event(
                connection,
                org_id=tenant.org_id,
                actor=principal.id,
                action="engagement.legal_hold_placed",
                object_type="legal_hold",
                object_id=hold,
                reason=body.reason,
            )
            row = connection.execute(
                select(LegalHold).where(LegalHold.id == hold)
            ).one()
            return LegalHoldOut.model_validate(row._mapping)

    @router.post("/v1/legal-holds/{hold_id}/release")
    def release_hold(
        request: Request,
        response: Response,
        hold_id: UUID,
        body: ReasonInput,
        org_id: OrgHeader,
    ) -> LegalHoldOut:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.MANAGE_LEGAL_HOLDS, True) as (
            connection,
            tenant,
            principal,
        ):
            _call(
                connection,
                "SELECT sentinel.release_legal_hold(:hold, :reason)",
                {"hold": hold_id, "reason": body.reason},
            )
            record_event(
                connection,
                org_id=tenant.org_id,
                actor=principal.id,
                action="engagement.legal_hold_released",
                object_type="legal_hold",
                object_id=hold_id,
                reason=body.reason,
            )
            row = connection.execute(
                select(LegalHold).where(LegalHold.id == hold_id)
            ).one()
            return LegalHoldOut.model_validate(row._mapping)

    @router.put("/v1/organizations/retention")
    def set_retention(
        request: Request, response: Response, body: RetentionInput, org_id: OrgHeader
    ) -> RetentionOut:
        response.headers.update(PRIVATE_HEADERS)
        with access(request, org_id, Permission.SET_RETENTION, True) as (
            connection,
            tenant,
            principal,
        ):
            _call(
                connection,
                "SELECT sentinel.set_retention_days(:days)",
                {"days": body.retention_days},
            )
            record_event(
                connection,
                org_id=tenant.org_id,
                actor=principal.id,
                action="organization.retention_set",
                object_type="organization",
                object_id=tenant.org_id,
                reason=f"retention_days={body.retention_days}",
            )
            days = connection.scalar(
                select(Organization.retention_days).where(
                    Organization.id == tenant.org_id
                )
            )
            return RetentionOut(retention_days=days)

    return router
