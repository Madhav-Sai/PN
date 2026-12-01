"""Owner-only reads of the organization's audit trail and its integrity check."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.audit import verify_chain
from packages.database.models import AuditEvent
from packages.domain.identity import UserId
from packages.domain.permissions import Permission


class AuditEventSummary(BaseModel):
    id: UUID
    sequence: int
    actor_id: UserId | None
    action: str
    object_type: str
    object_id: str
    object_revision: int | None
    outcome: str
    reason: str | None
    correlation_id: UUID
    event_time: datetime
    previous_hash: str
    event_hash: str


class AuditPage(BaseModel):
    events: list[AuditEventSummary]
    next_after: int | None


class AuditVerification(BaseModel):
    events: int
    intact: bool
    first_invalid_sequence: int | None


def audit_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/v1/audit-events")

    @router.get("")
    def page(
        request: Request,
        response: Response,
        org_id: OrgHeader,
        after: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> AuditPage:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_AUDIT
        ) as (connection, access, _):
            rows = (
                connection.execute(
                    select(*AuditEvent.__table__.columns)
                    .where(
                        AuditEvent.org_id == access.org_id,
                        AuditEvent.sequence > after,
                    )
                    .order_by(AuditEvent.sequence)
                    .limit(limit + 1)
                )
                .mappings()
                .all()
            )
            events = [AuditEventSummary.model_validate(row) for row in rows[:limit]]
            return AuditPage(
                events=events,
                next_after=events[-1].sequence if len(rows) > limit else None,
            )

    @router.get("/verification")
    def verification(
        request: Request, response: Response, org_id: OrgHeader
    ) -> AuditVerification:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_AUDIT
        ) as (connection, access, _):
            check = verify_chain(connection, access.org_id)
            return AuditVerification(
                events=check.events,
                intact=check.intact,
                first_invalid_sequence=check.first_invalid_sequence,
            )

    return router
