"""Create and inspect inert network assessment drafts."""

import hashlib
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from packages.auth.store import AuthStore
from packages.database.audit import record_event
from packages.database.models import Engagement
from packages.domain.identity import (
    AssessmentType,
    EngagementId,
    EngagementStatus,
    OrganizationId,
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

    @router.get("/{engagement_id}")
    def get(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> EngagementSummary:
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
            return EngagementSummary.model_validate(row)

    return router
