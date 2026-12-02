"""Versioned rules-of-engagement drafts for authorized network reviews."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.engine import Connection, Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import IdempotencyHeader, OrgHeader
from packages.auth.store import AuthStore
from packages.database.audit import record_denial, record_event
from packages.database.controls import global_stop_active
from packages.database.inventory import reclassify_assets
from packages.database.models import Engagement, ScopeRevision
from packages.database.scope_authorization import (
    ScopeDenial,
    ScopeDenied,
    authorized_scope,
)
from packages.domain.identity import (
    EngagementId,
    EngagementStatus,
    ScopeRevisionId,
    ScopeRevisionStatus,
    UserId,
)
from packages.domain.permissions import Permission
from packages.domain.scope import RulesOfEngagement

REVISION_FIELDS = (
    ScopeRevision.id,
    ScopeRevision.engagement_id,
    ScopeRevision.revision,
    ScopeRevision.rules,
    ScopeRevision.rules_hash,
    ScopeRevision.status,
    ScopeRevision.created_at,
    ScopeRevision.approved_by,
    ScopeRevision.approved_at,
    ScopeRevision.revoked_by,
    ScopeRevision.revoked_at,
)


class ScopeSummary(BaseModel):
    id: ScopeRevisionId
    engagement_id: EngagementId
    revision: int
    rules: dict[str, object]
    rules_hash: str
    status: ScopeRevisionStatus
    created_at: datetime
    approved_by: UserId | None
    approved_at: datetime | None
    revoked_by: UserId | None
    revoked_at: datetime | None


class ScopeAuthorization(BaseModel):
    engagement_id: EngagementId
    scope_revision_id: ScopeRevisionId
    revision: int
    rules_hash: str
    starts_at: datetime
    expires_at: datetime
    checked_at: datetime


def conflict(detail: str) -> HTTPException:
    return HTTPException(409, detail, headers=PRIVATE_HEADERS)


def lock_engagement(connection: Connection, engagement_id: EngagementId) -> None:
    # Serialize revision numbering and decisions for one engagement.
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"sentinel.scope:{engagement_id}"},
    )


def visible_revision(connection: Connection, scope_id: ScopeRevisionId) -> ScopeSummary:
    row = (
        connection.execute(select(*REVISION_FIELDS).where(ScopeRevision.id == scope_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "scope revision unavailable", headers=PRIVATE_HEADERS)
    return ScopeSummary.model_validate(row)


def scopes_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.post("/v1/engagements/{engagement_id}/scope-revisions", status_code=201)
    def create(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        rules: RulesOfEngagement,
        org_id: OrgHeader,
        idempotency_key: IdempotencyHeader,
    ) -> ScopeSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CREATE_SCOPE_DRAFT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            engagement = connection.scalar(
                select(Engagement.id).where(Engagement.id == engagement_id)
            )
            if engagement is None:
                raise HTTPException(
                    404, "engagement unavailable", headers=PRIVATE_HEADERS
                )

            lock_engagement(connection, engagement)
            scope_match = (
                ScopeRevision.org_id == access.org_id,
                ScopeRevision.engagement_id == engagement,
            )
            digest = rules.digest()
            row = (
                connection.execute(
                    select(*REVISION_FIELDS).where(
                        *scope_match, ScopeRevision.idempotency_key == idempotency_key
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                previous = connection.scalar(
                    select(func.max(ScopeRevision.revision)).where(*scope_match)
                )
                row = (
                    connection.execute(
                        insert(ScopeRevision)
                        .values(
                            org_id=access.org_id,
                            engagement_id=engagement,
                            revision=(previous or 0) + 1,
                            rules=rules.snapshot(),
                            rules_hash=digest,
                            idempotency_key=idempotency_key,
                            created_by=principal.id,
                            starts_at=rules.starts_at,
                            expires_at=rules.expires_at,
                        )
                        .returning(*REVISION_FIELDS)
                    )
                    .mappings()
                    .one()
                )
                record_event(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    action="scope.revision_created",
                    object_type="scope_revision",
                    object_id=row["id"],
                    object_revision=row["revision"],
                )
            elif row["rules_hash"] != digest:
                raise HTTPException(
                    409,
                    "request conflicts with a prior create",
                    headers=PRIVATE_HEADERS,
                )

            revision = ScopeSummary.model_validate(row)
            response.headers["Location"] = f"/v1/scope-revisions/{revision.id}"
            return revision

    @router.get("/v1/engagements/{engagement_id}/scope-revisions")
    def history(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> list[ScopeSummary]:
        """Every revision of the engagement's scope, newest first."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_SCOPE_DRAFT
        ) as (connection, _, _):
            if (
                connection.scalar(
                    select(Engagement.id).where(Engagement.id == engagement_id)
                )
                is None
            ):
                raise HTTPException(
                    404, "engagement unavailable", headers=PRIVATE_HEADERS
                )
            rows = connection.execute(
                select(*REVISION_FIELDS)
                .where(ScopeRevision.engagement_id == engagement_id)
                .order_by(ScopeRevision.revision.desc())
                .limit(200)
            ).mappings()
            return [ScopeSummary.model_validate(row) for row in rows]

    @router.get("/v1/scope-revisions/{scope_id}")
    def get(
        request: Request,
        response: Response,
        scope_id: ScopeRevisionId,
        org_id: OrgHeader,
    ) -> ScopeSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.READ_SCOPE_DRAFT,
        ) as (connection, _, _):
            row = (
                connection.execute(
                    select(*REVISION_FIELDS).where(ScopeRevision.id == scope_id)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise HTTPException(
                    404, "scope revision unavailable", headers=PRIVATE_HEADERS
                )
            return ScopeSummary.model_validate(row)

    @router.post("/v1/scope-revisions/{scope_id}/approval")
    def approve(
        request: Request,
        response: Response,
        scope_id: ScopeRevisionId,
        org_id: OrgHeader,
    ) -> ScopeSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.DECIDE_SCOPE,
            csrf_origin=origin,
        ) as (connection, access, principal):
            target = visible_revision(connection, scope_id)
            engagement_id = target.engagement_id
            lock_engagement(connection, engagement_id)
            target = visible_revision(connection, scope_id)
            if target.status == ScopeRevisionStatus.APPROVED:
                return target
            if target.status == ScopeRevisionStatus.REVOKED:
                raise conflict("scope revision was revoked")

            engagement = connection.execute(
                select(Engagement.status, Engagement.stop_flag).where(
                    Engagement.id == engagement_id
                )
            ).one()
            if engagement.stop_flag or engagement.status in {
                EngagementStatus.STOPPED,
                EngagementStatus.CLOSED,
            }:
                raise conflict("engagement is stopped or closed")
            if global_stop_active(connection):
                raise conflict("global stop is active")
            latest = connection.scalar(
                select(func.max(ScopeRevision.revision)).where(
                    ScopeRevision.engagement_id == engagement_id
                )
            )
            if target.revision != latest:
                raise conflict("a newer scope revision exists")
            expired = connection.execute(
                select(func.now() >= ScopeRevision.expires_at).where(
                    ScopeRevision.id == scope_id
                )
            ).scalar_one()
            if expired:
                raise conflict("scope revision has expired")

            # The approved revision replaces any earlier approval for this engagement.
            superseded = connection.execute(
                update(ScopeRevision)
                .where(
                    ScopeRevision.engagement_id == engagement_id,
                    ScopeRevision.status == ScopeRevisionStatus.APPROVED,
                )
                .values(status=ScopeRevisionStatus.REVOKED, revoked_by=principal.id)
                .returning(ScopeRevision.id, ScopeRevision.revision)
            ).all()
            for old in superseded:
                record_event(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    action="scope.superseded",
                    object_type="scope_revision",
                    object_id=old.id,
                    object_revision=old.revision,
                )
            row = (
                connection.execute(
                    update(ScopeRevision)
                    .where(ScopeRevision.id == scope_id)
                    .values(
                        status=ScopeRevisionStatus.APPROVED,
                        approved_by=principal.id,
                        approved_at=func.now(),
                    )
                    .returning(*REVISION_FIELDS)
                )
                .mappings()
                .one()
            )
            reclassify_assets(connection, engagement_id)
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="scope.approved",
                object_type="scope_revision",
                object_id=scope_id,
                object_revision=row["revision"],
            )
            return ScopeSummary.model_validate(row)

    @router.post("/v1/scope-revisions/{scope_id}/revocation")
    def revoke(
        request: Request,
        response: Response,
        scope_id: ScopeRevisionId,
        org_id: OrgHeader,
    ) -> ScopeSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.DECIDE_SCOPE,
            csrf_origin=origin,
        ) as (connection, access, principal):
            target = visible_revision(connection, scope_id)
            lock_engagement(connection, target.engagement_id)
            target = visible_revision(connection, scope_id)
            if target.status == ScopeRevisionStatus.REVOKED:
                return target
            if target.status == ScopeRevisionStatus.DRAFT:
                raise conflict("only an approved scope revision can be revoked")
            row = (
                connection.execute(
                    update(ScopeRevision)
                    .where(ScopeRevision.id == scope_id)
                    .values(
                        status=ScopeRevisionStatus.REVOKED,
                        revoked_by=principal.id,
                        revoked_at=func.now(),
                    )
                    .returning(*REVISION_FIELDS)
                )
                .mappings()
                .one()
            )
            reclassify_assets(connection, target.engagement_id)
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="scope.revoked",
                object_type="scope_revision",
                object_id=scope_id,
                object_revision=row["revision"],
            )
            return ScopeSummary.model_validate(row)

    @router.get("/v1/engagements/{engagement_id}/authorization")
    def authorization(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> ScopeAuthorization:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.READ_SCOPE_AUTHORIZATION,
        ) as (connection, access, principal):
            reason: ScopeDenial | None = None
            try:
                scope = authorized_scope(connection, engagement_id)
            except ScopeDenied as denied:
                reason = denied.reason
        if reason is ScopeDenial.ENGAGEMENT_UNAVAILABLE:
            raise HTTPException(404, "engagement unavailable", headers=PRIVATE_HEADERS)
        if reason is not None:
            # Written after the read transaction ends so the denial is kept.
            record_denial(
                engine,
                org_id=access.org_id,
                actor=principal.id,
                action="scope.denied",
                object_type="engagement",
                object_id=engagement_id,
                reason=reason.value,
            )
            raise HTTPException(
                403,
                {"detail": "scope authorization denied", "code": reason},
                headers=PRIVATE_HEADERS,
            )
        return ScopeAuthorization(
            engagement_id=scope.engagement_id,
            scope_revision_id=scope.scope_revision_id,
            revision=scope.revision,
            rules_hash=scope.rules_hash,
            starts_at=scope.starts_at,
            expires_at=scope.expires_at,
            checked_at=scope.checked_at,
        )

    return router
