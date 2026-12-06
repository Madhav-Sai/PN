"""Organization overview numbers for the dashboard charts.

Counts only: no finding text, no evidence. Row-level security limits them to what the
caller may see, and each part is computed only for roles that may read it.
"""

from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.models import Engagement, Finding, MethodologyCheck
from packages.domain.permissions import Permission, permits

PROGRESS_LIMIT = 20


class EngagementProgress(BaseModel):
    engagement_id: UUID
    name: str
    status: str
    applicable_checks: int | None
    assessed_checks: int | None
    open_findings: int | None
    confirmed_findings: int | None


class Overview(BaseModel):
    findings_by_status: dict[str, int] | None
    confirmed_by_severity: dict[str, int] | None
    engagements: list[EngagementProgress]


def dashboard_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/dashboard")
    def overview(request: Request, response: Response, org_id: OrgHeader) -> Overview:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ORGANIZATION
        ) as (connection, access, _):
            findings = permits(access.role, Permission.READ_FINDINGS)
            checks = permits(access.role, Permission.READ_CHECKS)
            by_status = by_severity = None
            if findings:
                by_status = {
                    str(status): int(count)
                    for status, count in connection.execute(
                        select(Finding.status, func.count()).group_by(Finding.status)
                    )
                }
                by_severity = {
                    str(severity or "unscored"): int(count)
                    for severity, count in connection.execute(
                        select(Finding.cvss_severity, func.count())
                        .where(Finding.status == "confirmed")
                        .group_by(Finding.cvss_severity)
                    )
                }
            progress: list[EngagementProgress] = []
            if permits(access.role, Permission.READ_ENGAGEMENT_DRAFT):
                recent = connection.execute(
                    select(Engagement.id, Engagement.name, Engagement.status)
                    .where(Engagement.status != "closed")
                    .order_by(Engagement.created_at.desc())
                    .limit(PROGRESS_LIMIT)
                ).all()
                ids = [row.id for row in recent]
                check_counts: dict[UUID, tuple[int, int]] = {}
                if checks and ids:
                    check_counts = {
                        row.engagement_id: (int(row.applicable), int(row.assessed))
                        for row in connection.execute(
                            select(
                                MethodologyCheck.engagement_id,
                                func.count()
                                .filter(MethodologyCheck.status != "not_applicable")
                                .label("applicable"),
                                func.count()
                                .filter(
                                    MethodologyCheck.status.in_(
                                        ("pass", "fail", "partial")
                                    )
                                )
                                .label("assessed"),
                            )
                            .where(MethodologyCheck.engagement_id.in_(ids))
                            .group_by(MethodologyCheck.engagement_id)
                        )
                    }
                finding_counts: dict[UUID, tuple[int, int]] = {}
                if findings and ids:
                    finding_counts = {
                        row.engagement_id: (int(row.open), int(row.confirmed))
                        for row in connection.execute(
                            select(
                                Finding.engagement_id,
                                func.sum(
                                    case(
                                        (
                                            Finding.status.in_(
                                                ("candidate", "needs_evidence")
                                            ),
                                            1,
                                        ),
                                        else_=0,
                                    )
                                ).label("open"),
                                func.sum(
                                    case((Finding.status == "confirmed", 1), else_=0)
                                ).label("confirmed"),
                            )
                            .where(Finding.engagement_id.in_(ids))
                            .group_by(Finding.engagement_id)
                        )
                    }
                for row in recent:
                    applicable, assessed = check_counts.get(row.id, (0, 0))
                    open_, confirmed = finding_counts.get(row.id, (0, 0))
                    progress.append(
                        EngagementProgress(
                            engagement_id=row.id,
                            name=row.name,
                            status=str(row.status),
                            applicable_checks=applicable if checks else None,
                            assessed_checks=assessed if checks else None,
                            open_findings=open_ if findings else None,
                            confirmed_findings=confirmed if findings else None,
                        )
                    )
        return Overview(
            findings_by_status=by_status,
            confirmed_by_severity=by_severity,
            engagements=progress,
        )

    return router
