"""Methodology check planning, listing and status decisions."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, ProgrammingError

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from apps.api.errors import refuse_revoked
from packages.auth.store import AuthStore
from packages.database.checks import (
    CheckRejected,
    CheckStatus,
    add_check_evidence,
    approve_not_applicable,
    decide_check,
    sync_checks,
)
from packages.database.coverage_report import coverage_report as compute_coverage
from packages.database.models import Asset, Engagement, MethodologyCheck
from packages.domain.identity import EngagementId
from packages.domain.methodology import LoadedCatalog
from packages.domain.permissions import Permission


class CheckOut(BaseModel):
    id: UUID
    catalog_name: str
    catalog_version: str
    check_id: str
    check_version: str
    asset_id: UUID | None
    service_id: UUID | None
    status: CheckStatus
    rationale: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    version: int
    # From the methodology catalog and inventory, for the checks screen (Tier 1).
    na_approved_by: UUID | None = None
    title: str = ""
    category: str = ""
    objective: str = ""
    limitations: str = ""
    asset: str | None = None


class SyncResult(BaseModel):
    created: int
    catalog: str
    catalog_sha256: str


class StatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: CheckStatus
    rationale: Annotated[str, Field(max_length=2000)] | None = None
    version: Annotated[int, Field(ge=1)]


class NaApprovalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Annotated[int, Field(ge=1)]


class CoverageOut(BaseModel):
    total: int
    applicable: int
    assessed: int
    completion: str
    by_status: dict[str, int]


class LimitItem(BaseModel):
    """An open item that limits what the coverage says: not assessed, and why."""

    id: UUID
    check_id: str
    title: str
    category: str
    asset_id: UUID | None
    status: str  # blocked, partial, inconclusive or not_applicable_unapproved
    rationale: str | None
    limitation: str  # The catalog's own statement of what the check cannot show.


class Exclusions(BaseModel):
    """Checks that exist but do not count, so the totals can be reconciled."""

    out_of_scope_assets: int
    other_catalog_versions: int


class CoverageReport(BaseModel):
    checks: CoverageOut
    by_category: dict[str, CoverageOut]
    in_scope_assets: int
    assessed_assets: int
    asset_completion: str
    catalog: str
    # Not-applicable checks still waiting for a reviewer: counted as pending above.
    na_awaiting_approval: int = 0
    excluded: Exclusions = Exclusions(out_of_scope_assets=0, other_catalog_versions=0)
    limits: list[LimitItem] = []
    limits_truncated: bool = False


CONFLICTS = {
    "stale_version": 409,
    "rationale_required": 422,
    "check_unavailable": 404,
    "evidence_required": 422,
}


class CheckEvidenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: UUID
    observation_id: UUID | None = None
    locator: Annotated[str, Field(min_length=1, max_length=256)]
    note: Annotated[str, Field(max_length=1000)] | None = None


def checks_router(
    store: AuthStore, engine: Engine, origin: str, catalog: LoadedCatalog
) -> APIRouter:
    router = APIRouter()

    def require_engagement(connection: object, engagement_id: EngagementId) -> None:
        if (
            connection.scalar(  # type: ignore[attr-defined]
                select(Engagement.id).where(Engagement.id == engagement_id)
            )
            is None
        ):
            raise HTTPException(404, "engagement unavailable", headers=PRIVATE_HEADERS)

    @router.post("/v1/engagements/{engagement_id}/checks/sync")
    def sync(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> SyncResult:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.MANAGE_CHECKS, csrf_origin=origin
        ) as (connection, access, principal):
            require_engagement(connection, engagement_id)
            created = sync_checks(
                connection,
                org_id=access.org_id,
                engagement_id=engagement_id,
                loaded=catalog,
                actor=principal.id,
            )
        return SyncResult(
            created=created,
            catalog=f"{catalog.catalog.name} {catalog.catalog.version}",
            catalog_sha256=catalog.sha256,
        )

    @router.get("/v1/engagements/{engagement_id}/checks")
    def listing(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
        status: CheckStatus | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 200,
        after: UUID | None = None,
    ) -> list[CheckOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_CHECKS
        ) as (connection, _, _):
            require_engagement(connection, engagement_id)
            query = select(*MethodologyCheck.__table__.columns).where(
                MethodologyCheck.engagement_id == engagement_id
            )
            if status is not None:
                query = query.where(MethodologyCheck.status == status)
            if after is not None:
                query = query.where(MethodologyCheck.id > after)
            rows = connection.execute(query.order_by(MethodologyCheck.id).limit(limit))
            checks = [CheckOut.model_validate(row) for row in rows.mappings()]
            names = dict(
                connection.execute(
                    select(Asset.id, Asset.canonical_identifier).where(
                        Asset.id.in_([c.asset_id for c in checks if c.asset_id])
                    )
                ).all()
            )
            for check in checks:
                check.asset = names.get(check.asset_id) if check.asset_id else None
                try:
                    definition = catalog.catalog.check(check.check_id)
                except KeyError:
                    continue  # From another catalog version: shown by its ID.
                check.title = definition.title
                check.category = definition.category
                check.objective = definition.objective
                check.limitations = definition.limitations
            return checks

    @router.get("/v1/engagements/{engagement_id}/coverage")
    def coverage_report(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> CoverageReport:
        response.headers.update(PRIVATE_HEADERS)
        # One snapshot for every count, so the totals reconcile under concurrent change.
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.READ_CHECKS,
            isolation="REPEATABLE READ",
        ) as (connection, _, _):
            require_engagement(connection, engagement_id)
            report = compute_coverage(connection, engagement_id, catalog)
        return CoverageReport.model_validate(report)

    @router.post("/v1/checks/{check_id}/evidence", status_code=201)
    def evidence(
        request: Request,
        response: Response,
        check_id: UUID,
        body: CheckEvidenceBody,
        org_id: OrgHeader,
    ) -> dict[str, UUID]:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.MANAGE_CHECKS,
                csrf_origin=origin,
            ) as (connection, access, principal):
                evidence_id = add_check_evidence(
                    connection,
                    org_id=access.org_id,
                    check_id=check_id,
                    artifact_id=body.artifact_id,
                    observation_id=body.observation_id,
                    locator=body.locator,
                    note=body.note,
                    actor=principal.id,
                )
        except CheckRejected as rejected:
            raise HTTPException(
                CONFLICTS.get(rejected.reason, 409),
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
        return {"id": evidence_id}

    @router.post("/v1/checks/{check_id}/na-approval")
    def approve_na(
        request: Request,
        response: Response,
        check_id: UUID,
        body: NaApprovalBody,
        org_id: OrgHeader,
    ) -> dict[str, str]:
        """Reviewer only: accept a lead's not-applicable decision so coverage excludes it."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.APPROVE_NOT_APPLICABLE,
                csrf_origin=origin,
            ) as (connection, access, principal):
                approve_not_applicable(
                    connection,
                    org_id=access.org_id,
                    check_id=check_id,
                    expected_version=body.version,
                    actor=principal.id,
                )
        except CheckRejected as rejected:
            raise HTTPException(
                {"not_not_applicable": 409, "decider_cannot_approve": 403}.get(
                    rejected.reason, CONFLICTS.get(rejected.reason, 409)
                ),
                {"detail": "approval refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return {"status": "approved"}

    @router.post("/v1/checks/{check_id}/status")
    def decide(
        request: Request,
        response: Response,
        check_id: UUID,
        body: StatusInput,
        org_id: OrgHeader,
    ) -> CheckOut:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.MANAGE_CHECKS,
                csrf_origin=origin,
            ) as (connection, access, principal):
                row = decide_check(
                    connection,
                    org_id=access.org_id,
                    check_id=check_id,
                    status=body.status,
                    rationale=body.rationale,
                    expected_version=body.version,
                    actor=principal.id,
                )
        except CheckRejected as rejected:
            raise HTTPException(
                CONFLICTS.get(rejected.reason, 409),
                {"detail": "status change refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return CheckOut.model_validate(row)

    return router
