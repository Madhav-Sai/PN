"""Retest rounds (M6-17): schedule and add evidence (lead), close (reviewer), read."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from apps.api.errors import refuse_revoked, require_in_tenant
from packages.auth.store import AuthStore
from packages.database.retests import (
    RetestRefused,
    add_retest_evidence,
    close_retest,
    finding_retests,
    schedule_retest,
)
from packages.domain.permissions import Permission

STATUS = {
    "finding_unavailable": 404,
    "retest_unavailable": 404,
    "artifact_unavailable": 404,
    "permission_denied": 403,
    "reviewer_required": 403,
    "reason_required": 422,
    "observation_mismatch": 422,
}


class ScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scheduled_for: date | None = None


class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: UUID
    observation_id: UUID | None = None
    locator: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    relation: Literal["shows_fixed", "shows_present", "context"]
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disposition: Literal[
        "fixed", "partially_fixed", "still_open", "accepted_risk", "unable_to_verify"
    ]
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)
    ]


class RetestEvidenceOut(BaseModel):
    id: UUID
    artifact_id: UUID
    observation_id: UUID | None
    locator: str
    relation: str
    note: str | None
    created_by: UUID
    created_at: datetime


class RetestOut(BaseModel):
    id: UUID
    finding_id: UUID
    round: int
    status: str
    scheduled_for: date | None
    requested_by: UUID
    requested_at: datetime
    disposition: str | None
    reason: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    evidence: list[RetestEvidenceOut]


def refused(error: RetestRefused) -> HTTPException:
    return HTTPException(
        STATUS.get(error.reason, 409),
        {"detail": "retest refused", "code": error.reason},
        headers=PRIVATE_HEADERS,
    )


def retests_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/findings/{finding_id}/retests")
    def listing(
        request: Request, response: Response, finding_id: UUID, org_id: OrgHeader
    ) -> list[RetestOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_FINDINGS
        ) as (connection, _, _):
            require_in_tenant(connection, "finding", finding_id)
            return [
                RetestOut.model_validate(r)
                for r in finding_retests(connection, finding_id)
            ]

    @router.post("/v1/findings/{finding_id}/retests", status_code=201)
    def schedule(
        request: Request,
        response: Response,
        finding_id: UUID,
        body: ScheduleInput,
        org_id: OrgHeader,
    ) -> dict[str, UUID]:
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
                retest = schedule_retest(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    finding_id=finding_id,
                    scheduled_for=body.scheduled_for,
                )
        except RetestRefused as error:
            raise refused(error) from None
        return {"id": retest}

    @router.post("/v1/retests/{retest_id}/evidence", status_code=201)
    def evidence(
        request: Request,
        response: Response,
        retest_id: UUID,
        body: EvidenceInput,
        org_id: OrgHeader,
    ) -> dict[str, UUID]:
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
                link = add_retest_evidence(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    retest_id=retest_id,
                    artifact_id=body.artifact_id,
                    observation_id=body.observation_id,
                    locator=body.locator,
                    relation=body.relation,
                    note=body.note,
                )
        except RetestRefused as error:
            raise refused(error) from None
        except IntegrityError as error:
            refuse_revoked(error)
            raise
        return {"id": link}

    @router.post("/v1/retests/{retest_id}/decision")
    def decide(
        request: Request,
        response: Response,
        retest_id: UUID,
        body: DecisionInput,
        org_id: OrgHeader,
    ) -> dict[str, str]:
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
                close_retest(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    retest_id=retest_id,
                    disposition=body.disposition,
                    reason=body.reason,
                )
        except RetestRefused as error:
            raise refused(error) from None
        return {"status": "completed", "disposition": body.disposition}

    return router
