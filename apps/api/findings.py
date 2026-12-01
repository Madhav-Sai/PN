"""Finding drafts and reads. Confirmation is a separate, reviewer-only workflow."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, ProgrammingError

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.findings import (
    EvidenceInput,
    InstanceInput,
    draft_finding,
    finding_detail,
)
from packages.database.models import Engagement, Finding
from packages.domain.identity import EngagementId
from packages.domain.permissions import Permission

type Short = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class InstanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: UUID
    service_id: UUID | None = None


class EvidenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: UUID
    observation_id: UUID | None = None
    locator: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    relation: Literal["supports", "contradicts", "context"]
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None


class DraftBody(BaseModel):
    """No status field: a draft cannot ask to be confirmed."""

    model_config = ConfigDict(extra="forbid")
    title: Short
    category: Annotated[str, StringConstraints(pattern=r"^[a-z_]{3,40}$")]
    summary: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]
    cwe: Annotated[str, StringConstraints(pattern=r"^CWE-[0-9]{1,5}$")] | None = None
    check_id: UUID | None = None
    instances: Annotated[list[InstanceBody], Field(min_length=1, max_length=500)]
    evidence: Annotated[list[EvidenceBody], Field(max_length=200)] = Field(
        default_factory=list
    )
    uncertainty: Literal["low", "medium", "high", "unknown"] = "unknown"


class FindingOut(BaseModel):
    id: UUID
    engagement_id: UUID
    title: str
    category: str
    summary: str
    cwe: str | None
    check_id: UUID | None
    origin: str
    status: str
    reviewed_by: UUID | None
    review_reason: str | None
    reviewed_at: datetime | None
    revision: int
    created_by: UUID
    created_at: datetime
    uncertainty: str
    instances: list[dict[str, object]] = []
    evidence: list[dict[str, object]] = []
    conflicts: dict[str, object] | None = None


def findings_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.post("/v1/engagements/{engagement_id}/findings", status_code=201)
    def create(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        body: DraftBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.DRAFT_FINDING,
                csrf_origin=origin,
            ) as (connection, access, principal):
                if (
                    connection.scalar(
                        select(Engagement.id).where(Engagement.id == engagement_id)
                    )
                    is None
                ):
                    raise HTTPException(
                        404, "engagement unavailable", headers=PRIVATE_HEADERS
                    )
                finding_id = draft_finding(
                    connection,
                    org_id=access.org_id,
                    engagement_id=engagement_id,
                    actor=principal.id,
                    origin="analyst",
                    title=body.title,
                    category=body.category,
                    summary=body.summary,
                    cwe=body.cwe,
                    check_id=body.check_id,
                    uncertainty=body.uncertainty,
                    instances=[
                        InstanceInput(i.asset_id, i.service_id) for i in body.instances
                    ],
                    evidence=[
                        EvidenceInput(
                            e.artifact_id,
                            e.locator,
                            e.relation,
                            e.observation_id,
                            e.note,
                        )
                        for e in body.evidence
                    ],
                )
                detail = finding_detail(connection, finding_id)
        except (IntegrityError, ProgrammingError):
            # References outside this engagement fail the composite keys or row security.
            raise HTTPException(
                422,
                {"detail": "invalid request", "code": "reference_outside_engagement"},
                headers=PRIVATE_HEADERS,
            ) from None
        response.headers["Location"] = f"/v1/findings/{finding_id}"
        return FindingOut.model_validate(detail)

    @router.get("/v1/findings/{finding_id}")
    def get(
        request: Request, response: Response, finding_id: UUID, org_id: OrgHeader
    ) -> FindingOut:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_FINDINGS
        ) as (connection, _, _):
            detail = finding_detail(connection, finding_id)
        if detail is None:
            raise HTTPException(404, "finding unavailable", headers=PRIVATE_HEADERS)
        return FindingOut.model_validate(detail)

    @router.get("/v1/engagements/{engagement_id}/findings")
    def listing(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
        status: Literal[
            "candidate", "needs_evidence", "confirmed", "rejected", "duplicate"
        ]
        | None = None,
    ) -> list[FindingOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_FINDINGS
        ) as (connection, _, _):
            query = select(*Finding.__table__.columns).where(
                Finding.engagement_id == engagement_id
            )
            if status is not None:
                query = query.where(Finding.status == status)
            rows = connection.execute(
                query.order_by(Finding.created_at, Finding.id)
            ).mappings()
            return [FindingOut.model_validate(dict(row)) for row in rows]

    return router
