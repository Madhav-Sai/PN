"""Versioned rules-of-engagement drafts for authorized network reviews."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, insert, select, text
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import IdempotencyHeader, OrgHeader
from packages.auth.store import AuthStore
from packages.database.models import Engagement, ScopeRevision
from packages.domain.identity import EngagementId, ScopeRevisionId, ScopeRevisionStatus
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
)


class ScopeSummary(BaseModel):
    id: ScopeRevisionId
    engagement_id: EngagementId
    revision: int
    rules: dict[str, object]
    rules_hash: str
    status: ScopeRevisionStatus
    created_at: datetime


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

            # Allocate revision numbers serially, including concurrent requests for the same draft.
            connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"sentinel.scope:{engagement}"},
            )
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
            elif row["rules_hash"] != digest:
                raise HTTPException(
                    409,
                    "request conflicts with a prior create",
                    headers=PRIVATE_HEADERS,
                )

            revision = ScopeSummary.model_validate(row)
            response.headers["Location"] = f"/v1/scope-revisions/{revision.id}"
            return revision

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

    return router
