"""Report data snapshots (M6-09): create, list and read. Snapshots never change."""

import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.report_snapshots import (
    SnapshotRecord,
    SnapshotRefused,
    create_snapshot,
    get_snapshot_record,
    list_snapshots,
    snapshot_content,
)
from packages.domain.identity import EngagementId
from packages.domain.methodology import LoadedCatalog
from packages.domain.permissions import Permission
from packages.domain.report_export import EXPORTS, render

REFUSED = {
    "engagement_unavailable": 404,
    "snapshot_unavailable": 404,
    "scope_never_approved": 409,
    "concurrent_snapshot": 409,
    "snapshot_integrity_failure": 409,
}


class SnapshotOut(BaseModel):
    id: UUID
    engagement_id: UUID
    revision: int
    schema_version: str
    scope_revision: int
    content_sha256: str
    created_by: UUID
    created_at: datetime

    @classmethod
    def of(cls, record: SnapshotRecord) -> "SnapshotOut":
        return cls.model_validate(record, from_attributes=True)


class SnapshotDetail(SnapshotOut):
    content: dict[str, Any]


def refused(error: SnapshotRefused) -> HTTPException:
    return HTTPException(
        REFUSED.get(error.reason, 409),
        {"detail": "snapshot refused", "code": error.reason},
        headers=PRIVATE_HEADERS,
    )


def reports_router(
    store: AuthStore, engine: Engine, origin: str, catalog: LoadedCatalog
) -> APIRouter:
    router = APIRouter()

    @router.post("/v1/engagements/{engagement_id}/report-snapshots", status_code=201)
    def create(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> SnapshotOut:
        """Fix the engagement's reviewed state now. Every read sees one snapshot."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.CREATE_REPORT_SNAPSHOT,
                csrf_origin=origin,
                isolation="REPEATABLE READ",
            ) as (connection, access, principal):
                record = create_snapshot(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    engagement_id=engagement_id,
                    catalog=catalog,
                )
        except SnapshotRefused as error:
            raise refused(error) from None
        response.headers["Location"] = f"/v1/report-snapshots/{record.id}"
        return SnapshotOut.of(record)

    @router.get("/v1/engagements/{engagement_id}/report-snapshots")
    def listing(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> list[SnapshotOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_REPORTS
        ) as (connection, _, _):
            return [
                SnapshotOut.of(r) for r in list_snapshots(connection, engagement_id)
            ]

    @router.get("/v1/report-snapshots/{snapshot_id}")
    def one(
        request: Request, response: Response, snapshot_id: UUID, org_id: OrgHeader
    ) -> SnapshotDetail:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_REPORTS
            ) as (connection, _, _):
                record = get_snapshot_record(connection, snapshot_id)
                text, _ = snapshot_content(connection, snapshot_id)
        except SnapshotRefused as error:
            raise refused(error) from None
        return SnapshotDetail(
            **SnapshotOut.of(record).model_dump(), content=json.loads(text)
        )

    @router.get("/v1/report-snapshots/{snapshot_id}/exports/{name}")
    def export(
        request: Request,
        snapshot_id: UUID,
        name: Literal["report.md", "remediation.csv", "coverage.csv"],
        org_id: OrgHeader,
    ) -> Response:
        """A file rendered only from the snapshot; the same snapshot gives the same bytes."""
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_REPORTS
            ) as (connection, _, _):
                record = get_snapshot_record(connection, snapshot_id)
                text, digest = snapshot_content(connection, snapshot_id)
        except SnapshotRefused as error:
            raise refused(error) from None
        body = render(
            name,
            json.loads(text),
            {"revision": record.revision, "content_sha256": digest},
        )
        stem, _, extension = name.partition(".")
        return Response(
            content=body.encode("utf-8"),
            media_type=EXPORTS[name][0],
            headers={
                **PRIVATE_HEADERS,
                "Content-Disposition": (
                    f'attachment; filename="{stem}-r{record.revision}.{extension}"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Snapshot-SHA256": digest,
            },
        )

    return router
