"""Create and inspect inert network assessment drafts."""

import hashlib
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import case, false, func, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, Engine, RowMapping

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from packages.auth.store import AuthStore
from packages.database.audit import record_event
from packages.database.controls import global_stop_active
from packages.database.inventory import reclassify_assets
from packages.database.models import Engagement, ScopeRevision
from packages.database.run_control import redispatch_queued
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.domain.identity import (
    AssessmentType,
    EngagementId,
    EngagementStatus,
    OrganizationId,
    ScopeRevisionStatus,
)
from packages.domain.permissions import Permission

type OrgHeader = Annotated[OrganizationId, Header(alias="X-Organization-ID")]
type IdempotencyHeader = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9_.:-]+$",
    ),
]
DRAFT_FIELDS = (
    Engagement.id,
    Engagement.name,
    Engagement.assessment_type,
    Engagement.status,
    Engagement.version,
    Engagement.created_at,
    Engagement.stopped_at,
    Engagement.stop_reason,
    Engagement.closed_at,
)


class DraftCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
    ]
    assessment_type: AssessmentType = AssessmentType.NETWORK


class EngagementSummary(BaseModel):
    id: EngagementId
    name: str
    assessment_type: AssessmentType
    status: EngagementStatus
    version: int
    created_at: datetime
    stopped_at: datetime | None = None
    stop_reason: str | None = None
    closed_at: datetime | None = None


class ScopeState(BaseModel):
    """The newest scope revision, and whether any approved scope is in force now."""

    latest_revision: int | None
    latest_status: ScopeRevisionStatus | None
    in_force_revision: int | None
    in_force_until: datetime | None


class EngagementListItem(EngagementSummary):
    scope: ScopeState


class InForce(BaseModel):
    revision: int
    starts_at: datetime
    expires_at: datetime


class EngagementDetail(EngagementSummary):
    """With the server's own authorization verdict (authorized_scope), not a guess."""

    in_force: InForce | None
    not_in_force_reason: str | None


class ControlInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]


def engagements_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter(prefix="/v1/engagements")

    @router.post("", status_code=201)
    def create(
        request: Request,
        response: Response,
        draft: DraftCreate,
        org_id: OrgHeader,
        idempotency_key: IdempotencyHeader,
    ) -> EngagementSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CREATE_ENGAGEMENT_DRAFT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            digest = hashlib.sha256(draft.model_dump_json().encode("utf-8")).hexdigest()
            statement = (
                insert(Engagement)
                .values(
                    org_id=access.org_id,
                    lead_id=principal.id,
                    name=draft.name,
                    assessment_type=draft.assessment_type,
                    idempotency_key=idempotency_key,
                    request_digest=digest,
                )
                .on_conflict_do_nothing(constraint="uq_engagement_create_key")
                .returning(*DRAFT_FIELDS)
            )
            row = connection.execute(statement).mappings().one_or_none()
            if row is not None:
                record_event(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    action="engagement.created",
                    object_type="engagement",
                    object_id=row["id"],
                    object_revision=row["version"],
                )
            else:
                row = (
                    connection.execute(
                        select(*DRAFT_FIELDS, Engagement.request_digest).where(
                            Engagement.org_id == access.org_id,
                            Engagement.lead_id == principal.id,
                            Engagement.idempotency_key == idempotency_key,
                        )
                    )
                    .mappings()
                    .one()
                )
                if row["request_digest"] != digest:
                    raise HTTPException(
                        409,
                        "request conflicts with a prior create",
                        headers=PRIVATE_HEADERS,
                    )
            summary = EngagementSummary.model_validate(row)
            response.headers["Location"] = f"/v1/engagements/{summary.id}"
            return summary

    @router.get("")
    def list_engagements(
        request: Request,
        response: Response,
        org_id: OrgHeader,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        before: Annotated[datetime | None, Query()] = None,
    ) -> list[EngagementListItem]:
        """Newest first. Page with `before` = the last item's created_at."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ENGAGEMENT_DRAFT
        ) as (connection, _, _):
            latest = (
                select(ScopeRevision.revision, ScopeRevision.status)
                .where(ScopeRevision.engagement_id == Engagement.id)
                .order_by(ScopeRevision.revision.desc())
                .limit(1)
                .lateral()
            )
            # Mirrors authorized_scope(): only the newest decided revision counts.
            decided = (
                select(
                    ScopeRevision.revision,
                    ScopeRevision.status,
                    ScopeRevision.starts_at,
                    ScopeRevision.expires_at,
                )
                .where(
                    ScopeRevision.engagement_id == Engagement.id,
                    ScopeRevision.status != ScopeRevisionStatus.DRAFT,
                )
                .order_by(
                    ScopeRevision.approved_at.desc(), ScopeRevision.revision.desc()
                )
                .limit(1)
                .lateral()
            )
            # A global stop denies every scope, as authorized_scope() does.
            in_force = (
                (false() if global_stop_active(connection) else true())
                & (decided.c.status == ScopeRevisionStatus.APPROVED)
                & (decided.c.starts_at <= func.now())
                & (decided.c.expires_at > func.now())
                & (Engagement.status.not_in(("stopped", "closed")))
                & ~Engagement.stop_flag
            )
            query = (
                select(
                    *DRAFT_FIELDS,
                    latest.c.revision.label("latest_revision"),
                    latest.c.status.label("latest_status"),
                    case((in_force, decided.c.revision)).label("in_force_revision"),
                    case((in_force, decided.c.expires_at)).label("in_force_until"),
                )
                .outerjoin(latest, true())
                .outerjoin(decided, true())
                .order_by(Engagement.created_at.desc(), Engagement.id.desc())
                .limit(limit)
            )
            if before is not None:
                query = query.where(Engagement.created_at < before)
            items = []
            for row in connection.execute(query).mappings():
                values = dict(row)
                scope = ScopeState(
                    **{key: values.pop(key) for key in ScopeState.model_fields}
                )
                items.append(EngagementListItem(**values, scope=scope))
            return items

    @router.get("/{engagement_id}")
    def get(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> EngagementDetail:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ENGAGEMENT_DRAFT
        ) as (connection, _, _):
            row = (
                connection.execute(
                    select(*DRAFT_FIELDS).where(Engagement.id == engagement_id)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise HTTPException(
                    404, "engagement unavailable", headers=PRIVATE_HEADERS
                )
            in_force: InForce | None = None
            reason: str | None = None
            try:
                scope = authorized_scope(connection, engagement_id)
            except ScopeDenied as denied:
                reason = denied.reason.value
            else:
                in_force = InForce(
                    revision=scope.revision,
                    starts_at=scope.starts_at,
                    expires_at=scope.expires_at,
                )
            return EngagementDetail(
                **row, in_force=in_force, not_in_force_reason=reason
            )

    @router.post("/{engagement_id}/stop")
    def stop(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        body: ControlInput,
        org_id: OrgHeader,
    ) -> EngagementSummary:
        """Durably stop new work. Takes effect for every later authorization check."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CONTROL_ENGAGEMENT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            current = locked_engagement(connection, engagement_id)
            if current["status"] == EngagementStatus.STOPPED:
                return EngagementSummary.model_validate(current)
            if current["status"] == EngagementStatus.CLOSED:
                raise HTTPException(
                    409, "engagement is closed", headers=PRIVATE_HEADERS
                )
            row = (
                connection.execute(
                    update(Engagement)
                    .where(Engagement.id == engagement_id)
                    .values(
                        status=EngagementStatus.STOPPED,
                        stop_flag=True,
                        stopped_by=principal.id,
                        stopped_at=func.now(),
                        stop_reason=body.reason,
                        version=Engagement.version + 1,
                    )
                    .returning(*DRAFT_FIELDS)
                )
                .mappings()
                .one()
            )
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="engagement.stopped",
                object_type="engagement",
                object_id=engagement_id,
                object_revision=row["version"],
                reason=body.reason,
            )
            return EngagementSummary.model_validate(row)

    @router.post("/{engagement_id}/close")
    def close(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        body: ControlInput,
        org_id: OrgHeader,
    ) -> EngagementSummary:
        """End the engagement for good: no further work, and the retention clock and
        deletion requests (M7-09) start from here. Closed is terminal."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CONTROL_ENGAGEMENT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            current = locked_engagement(connection, engagement_id)
            if current["status"] == EngagementStatus.CLOSED:
                return EngagementSummary.model_validate(current)
            # Every other status (draft, active, stopped) may close.
            row = (
                connection.execute(
                    update(Engagement)
                    .where(Engagement.id == engagement_id)
                    .values(
                        status=EngagementStatus.CLOSED,
                        version=Engagement.version + 1,
                    )
                    .returning(*DRAFT_FIELDS)
                )
                .mappings()
                .one()
            )
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="engagement.closed",
                object_type="engagement",
                object_id=engagement_id,
                object_revision=row["version"],
                reason=body.reason,
            )
            return EngagementSummary.model_validate(row)

    @router.post("/{engagement_id}/resume")
    def resume(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        body: ControlInput,
        org_id: OrgHeader,
    ) -> EngagementSummary:
        """Clear a stop. Every approved scope is revoked, forcing a fresh authorization."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CONTROL_ENGAGEMENT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            current = locked_engagement(connection, engagement_id)
            if current["status"] != EngagementStatus.STOPPED:
                raise HTTPException(
                    409, "engagement is not stopped", headers=PRIVATE_HEADERS
                )
            if global_stop_active(connection):
                raise HTTPException(
                    409, "global stop is active", headers=PRIVATE_HEADERS
                )
            revoked = connection.execute(
                update(ScopeRevision)
                .where(
                    ScopeRevision.engagement_id == engagement_id,
                    ScopeRevision.status == ScopeRevisionStatus.APPROVED,
                )
                .values(status=ScopeRevisionStatus.REVOKED, revoked_by=principal.id)
                .returning(ScopeRevision.id, ScopeRevision.revision)
            ).all()
            for scope in revoked:
                record_event(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    action="scope.revoked",
                    object_type="scope_revision",
                    object_id=scope.id,
                    object_revision=scope.revision,
                    reason="engagement resumed; fresh authorization required",
                )
            row = (
                connection.execute(
                    update(Engagement)
                    .where(Engagement.id == engagement_id)
                    .values(
                        status=EngagementStatus.DRAFT,
                        stop_flag=False,
                        stopped_by=None,
                        stopped_at=None,
                        stop_reason=None,
                        version=Engagement.version + 1,
                    )
                    .returning(*DRAFT_FIELDS)
                )
                .mappings()
                .one()
            )
            reclassify_assets(connection, engagement_id)
            # Intents dispatched during the stop were refused; dispatch them again so
            # each queued task is leased or (scope revoked above) moved to blocked.
            redispatch_queued(connection, engagement_id)
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="engagement.resumed",
                object_type="engagement",
                object_id=engagement_id,
                object_revision=row["version"],
                reason=body.reason,
            )
            return EngagementSummary.model_validate(row)

    return router


def locked_engagement(
    connection: Connection, engagement_id: EngagementId
) -> RowMapping:
    row = (
        connection.execute(
            select(*DRAFT_FIELDS)
            .where(Engagement.id == engagement_id)
            .with_for_update()
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "engagement unavailable", headers=PRIVATE_HEADERS)
    return row
