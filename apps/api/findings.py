"""Finding drafts and reads. Confirmation is a separate, reviewer-only workflow."""

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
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
from apps.api.errors import refuse_revoked, require_in_tenant
from packages.auth.store import AuthStore
from packages.database.findings import (
    EvidenceInput,
    InstanceInput,
    MergeRejected,
    ReviewRejected,
    ScoreRejected,
    add_finding_evidence,
    add_validation,
    draft_finding,
    edit_finding,
    finding_detail,
    finding_revisions,
    link_advisory,
    merge_duplicate,
    review_finding,
    set_business_context,
    set_cvss,
    suggest_duplicates,
)
from packages.database.models import Engagement, Finding
from packages.domain.advisories import Advisory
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


class BusinessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criticality: Literal["low", "medium", "high", "critical", "unknown"]
    exposure: Literal["isolated", "internal", "internet", "unknown"]
    rationale: Annotated[str, Field(min_length=10, max_length=2000)]


class ValidationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_link_id: UUID
    method: Literal[
        "manual_reproduction",
        "configuration_review",
        "authenticated_check",
        "vendor_confirmation",
        "client_confirmation",
    ]
    # What the check did not cover. Length cannot prove quality: the reviewer reads it.
    limitations: Annotated[str, Field(min_length=10, max_length=2000)]


class FindingOut(BaseModel):
    id: UUID
    engagement_id: UUID
    title: str
    category: str
    summary: str
    cwe: str | None
    check_id: UUID | None
    origin: str
    # P-02: analyst_supplied, deterministic_rule or ai_inference (detail only).
    provenance: str | None = None
    # P-07: independent manual checks, with method and limitations (detail only).
    validations: list[dict[str, object]] = []
    # P-08: criticality, exposure, priority (P1-P4 or unknown) and the rule used.
    business: dict[str, object] | None = None
    status: str
    reviewed_by: UUID | None
    review_reason: str | None
    reviewed_at: datetime | None
    revision: int
    created_by: UUID
    created_at: datetime
    uncertainty: str
    duplicate_of: UUID | None = None
    cvss_version: str | None = None
    cvss_vector: str | None = None
    cvss_score: Decimal | None = None
    cvss_severity: str | None = None
    cvss_rationale: str | None = None
    cvss_calculator: str | None = None
    instances: list[dict[str, object]] = []
    evidence: list[dict[str, object]] = []
    # True when any cited evidence was revoked after linking (H-09).
    evidence_revoked: bool = False
    conflicts: dict[str, object] | None = None


class SuggestionOut(BaseModel):
    finding_id: UUID
    score: float
    reasons: list[str]


class MergeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: UUID
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)
    ]
    revision: Annotated[int, Field(ge=1)]


class CvssBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vector: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None
    )
    # Why these metric values (or why the score is cleared). Required: no silent scores.
    rationale: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)
    ]
    revision: Annotated[int, Field(ge=1)]


SCORE_STATUS = {
    "unscorable_vector": 422,
    "rationale_required": 422,
    "finding_unavailable": 404,
    "stale_revision": 409,
    "finding_closed": 409,
}


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["confirm", "reject", "needs_evidence"]
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)
    ]
    revision: Annotated[int, Field(ge=1)]


REVIEW_STATUS = {
    "reason_required": 422,
    "finding_unavailable": 404,
    "stale_revision": 409,
    "already_decided": 409,
    "author_cannot_review": 403,
    "confirmation_requirements_unmet": 422,
    "manual_validation_required": 422,
    "independent_evidence_required": 422,
    "limitations_required": 422,
    "invalid_method": 422,
    "evidence_revoked": 409,
}


class EditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Short | None = None
    category: Annotated[str, StringConstraints(pattern=r"^[a-z_]{3,40}$")] | None = None
    summary: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
        ]
        | None
    ) = None
    cwe: Annotated[str, StringConstraints(pattern=r"^CWE-[0-9]{1,5}$")] | None = None
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)
    ]
    revision: Annotated[int, Field(ge=1)]


class RevisionOut(BaseModel):
    revision: int
    status: str
    snapshot: dict[str, object]
    changed_by: UUID | None
    changed_at: datetime


MERGE_STATUS = {
    "finding_unavailable": 404,
    "different_engagement": 422,
    "stale_revision": 409,
    "finding_closed": 409,
    "reason_required": 422,
}


class AddEvidenceBody(EvidenceBody):
    revision: Annotated[int, Field(ge=1)]


class AdvisoryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    advisory_id: Annotated[str, StringConstraints(max_length=24)]
    service_id: UUID


def findings_router(
    store: AuthStore,
    engine: Engine,
    origin: str,
    advisories: Mapping[str, Advisory] | None = None,
) -> APIRouter:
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
        except (IntegrityError, ProgrammingError) as error:
            refuse_revoked(error)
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
            require_in_tenant(connection, "engagement", engagement_id)
            query = select(*Finding.__table__.columns).where(
                Finding.engagement_id == engagement_id
            )
            if status is not None:
                query = query.where(Finding.status == status)
            rows = connection.execute(
                query.order_by(Finding.created_at, Finding.id)
            ).mappings()
            return [FindingOut.model_validate(dict(row)) for row in rows]

    @router.get("/v1/findings/{finding_id}/duplicate-suggestions")
    def suggestions(
        request: Request, response: Response, finding_id: UUID, org_id: OrgHeader
    ) -> list[SuggestionOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.MERGE_FINDINGS
        ) as (connection, _, _):
            if finding_detail(connection, finding_id) is None:
                raise HTTPException(404, "finding unavailable", headers=PRIVATE_HEADERS)
            return [
                SuggestionOut(
                    finding_id=s.finding_id, score=s.score, reasons=list(s.reasons)
                )
                for s in suggest_duplicates(connection, finding_id)
            ]

    @router.post("/v1/findings/{finding_id}/cvss")
    def score(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: CvssBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """The score is always computed here from the vector; it is never accepted as input."""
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
                set_cvss(
                    connection,
                    org_id=access.org_id,
                    finding_id=finding_id,
                    vector=body.vector,
                    rationale=body.rationale,
                    expected_revision=body.revision,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except ScoreRejected as rejected:
            raise HTTPException(
                SCORE_STATUS.get(rejected.reason, 409),
                {"detail": "score refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    @router.post("/v1/findings/{finding_id}/review")
    def review(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: ReviewBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """Reviewer only. Confirmation needs a reason and supporting evidence."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.REVIEW_FINDINGS,
                csrf_origin=origin,
            ) as (connection, access, principal):
                review_finding(
                    connection,
                    org_id=access.org_id,
                    finding_id=finding_id,
                    decision=body.decision,
                    reason=body.reason,
                    expected_revision=body.revision,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except ReviewRejected as rejected:
            raise HTTPException(
                REVIEW_STATUS.get(rejected.reason, 409),
                {"detail": "review refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    @router.post("/v1/findings/{finding_id}/edit")
    def edit(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: EditBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """Edits keep history; a confirmed finding whose content changes needs re-review."""
        response.headers.update(PRIVATE_HEADERS)
        changes = body.model_dump(
            exclude_none=True, include={"title", "category", "summary", "cwe"}
        )
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.DRAFT_FINDING,
                csrf_origin=origin,
            ) as (connection, access, principal):
                edit_finding(
                    connection,
                    org_id=access.org_id,
                    finding_id=finding_id,
                    changes=changes,
                    expected_revision=body.revision,
                    reason=body.reason,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except ReviewRejected as rejected:
            raise HTTPException(
                {"invalid_changes": 422}.get(
                    rejected.reason, REVIEW_STATUS.get(rejected.reason, 409)
                ),
                {"detail": "edit refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    @router.get("/v1/findings/{finding_id}/revisions")
    def revisions(
        request: Request, response: Response, finding_id: UUID, org_id: OrgHeader
    ) -> list[RevisionOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_FINDINGS
        ) as (connection, _, _):
            rows = finding_revisions(connection, finding_id)
        if not rows:
            raise HTTPException(404, "finding unavailable", headers=PRIVATE_HEADERS)
        return [RevisionOut.model_validate(row) for row in rows]

    @router.post("/v1/findings/{finding_id}/evidence")
    def add_evidence(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: AddEvidenceBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """Add evidence; a confirmed finding returns to review because it changed."""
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
                add_finding_evidence(
                    connection,
                    org_id=access.org_id,
                    finding_id=finding_id,
                    evidence=EvidenceInput(
                        body.artifact_id,
                        body.locator,
                        body.relation,
                        body.observation_id,
                        body.note,
                    ),
                    expected_revision=body.revision,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except ReviewRejected as rejected:
            raise HTTPException(
                REVIEW_STATUS.get(rejected.reason, 409),
                {"detail": "evidence refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        except (IntegrityError, ProgrammingError) as error:
            refuse_revoked(error)
            raise HTTPException(
                422,
                {"detail": "invalid request", "code": "reference_outside_engagement"},
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    @router.post("/v1/findings/{finding_id}/validations", status_code=201)
    def validate(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: ValidationBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """Record an independent manual check (P-07): method, limitations and the
        analyst-collected evidence it rests on. Needed before a model finding can be
        confirmed, by a reviewer other than the validator."""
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
                add_validation(
                    connection,
                    org_id=access.org_id,
                    finding_id=finding_id,
                    evidence_link_id=body.evidence_link_id,
                    method=body.method,
                    limitations=body.limitations,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except ReviewRejected as rejected:
            raise HTTPException(
                REVIEW_STATUS.get(rejected.reason, 422),
                {"detail": "validation refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        except (IntegrityError, ProgrammingError):
            raise HTTPException(
                422,
                {
                    "detail": "validation refused",
                    "code": "independent_evidence_required",
                },
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    @router.post("/v1/findings/{finding_id}/business-context", status_code=201)
    def business(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: BusinessBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """Record business context (P-08). Priority is computed from it and the CVSS
        rating by a fixed table; CVSS itself is never changed."""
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
                set_business_context(
                    connection,
                    org_id=access.org_id,
                    finding_id=finding_id,
                    criticality=body.criticality,
                    exposure=body.exposure,
                    rationale=body.rationale,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except ReviewRejected as rejected:
            raise HTTPException(
                REVIEW_STATUS.get(rejected.reason, 422),
                {"detail": "context refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    @router.post("/v1/findings/{finding_id}/advisory-matches")
    def advisory(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: AdvisoryBody,
        org_id: OrgHeader,
    ) -> dict[str, str]:
        """The basis is computed from the service's evidence, never supplied by the caller."""
        response.headers.update(PRIVATE_HEADERS)
        if not advisories:
            raise HTTPException(
                503, "advisory catalog unavailable", headers=PRIVATE_HEADERS
            )
        item = advisories.get(body.advisory_id)
        if item is None:
            raise HTTPException(404, "advisory unknown", headers=PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.DRAFT_FINDING,
                csrf_origin=origin,
            ) as (connection, access, principal):
                engagement = connection.scalar(
                    select(Finding.engagement_id).where(Finding.id == finding_id)
                )
                if engagement is None:
                    raise HTTPException(
                        404, "finding unavailable", headers=PRIVATE_HEADERS
                    )
                basis = link_advisory(
                    connection,
                    org_id=access.org_id,
                    engagement_id=engagement,
                    finding_id=finding_id,
                    service_id=body.service_id,
                    advisory=item,
                    actor=principal.id,
                )
        except (IntegrityError, ProgrammingError) as error:
            refuse_revoked(error)
            raise HTTPException(
                422,
                {"detail": "invalid request", "code": "reference_outside_engagement"},
                headers=PRIVATE_HEADERS,
            ) from None
        return {"advisory_id": item.id, "basis": basis.value}

    @router.post("/v1/findings/{finding_id}/merge")
    def merge(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: MergeBody,
        org_id: OrgHeader,
    ) -> FindingOut:
        """Manual only: mark this finding a duplicate of the target, keeping its history."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.MERGE_FINDINGS,
                csrf_origin=origin,
            ) as (connection, access, principal):
                merge_duplicate(
                    connection,
                    org_id=access.org_id,
                    source_id=finding_id,
                    target_id=body.target_id,
                    expected_revision=body.revision,
                    reason=body.reason,
                    actor=principal.id,
                )
                detail = finding_detail(connection, finding_id)
        except MergeRejected as rejected:
            raise HTTPException(
                MERGE_STATUS.get(rejected.reason, 409),
                {"detail": "merge refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return FindingOut.model_validate(detail)

    return router
