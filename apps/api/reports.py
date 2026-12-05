"""Report data snapshots (M6-09): create, list and read. Snapshots never change."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from apps.api.errors import require_in_tenant
from packages.ai.contracts import ModelRequest
from packages.ai.narrative import Outcome as NarrativeOutcome
from packages.ai.narrative import draft_narrative
from packages.ai.router import ModelRouter, Routed
from packages.auth.store import AuthStore
from packages.database.artifacts import revoked_among
from packages.database.audit import Outcome, record_event
from packages.database.exports import export_findings, export_records
from packages.database.report_narratives import (
    get_narrative_record,
    list_narratives,
    narrative_content,
    store_narrative,
)
from packages.database.report_releases import (
    ReleaseRefused,
    get_release,
    list_releases,
    release_of_snapshot,
    release_snapshot,
)
from packages.database.report_snapshots import (
    SnapshotRecord,
    SnapshotRefused,
    create_snapshot,
    get_snapshot_record,
    list_snapshots,
    scope_revoked,
    snapshot_content,
)
from packages.database.usage import record_usage
from packages.domain.export_mapping import FieldTemplate, dry_run, load_template
from packages.domain.identity import EngagementId
from packages.domain.methodology import LoadedCatalog
from packages.domain.permissions import Permission
from packages.domain.report_documents import DOCUMENTS
from packages.domain.report_export import EXPORTS, render
from packages.domain.report_qa import check_release, cited_artifacts
from packages.integrations.remote_reports import RemoteReports

REFUSED = {
    "engagement_unavailable": 404,
    "snapshot_unavailable": 404,
    "narrative_unavailable": 404,
    "narrative_integrity_failure": 409,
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


class IssueOut(BaseModel):
    check: str
    where: str
    detail: str


class QaOut(BaseModel):
    snapshot_id: UUID
    narrative_id: UUID | None
    passed: bool
    blockers: list[IssueOut]
    warnings: list[IssueOut]


class ReleaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)
    ]
    narrative_id: UUID | None = None
    amends_release_id: UUID | None = None


class ReleaseOut(BaseModel):
    id: UUID
    engagement_id: UUID
    snapshot_id: UUID
    snapshot_sha256: str
    narrative_id: UUID | None
    amends_release_id: UUID | None
    reason: str
    approved_by: UUID
    approved_at: datetime


RELEASE_STATUS = {
    "already_released": 409,
    "already_amended": 409,
    "amendment_not_newer": 409,
    "narrative_mismatch": 409,
    "snapshot_changed": 409,
    "not_a_reviewer": 403,
    "release_unavailable": 404,
}


class ExportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_ref: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]


class NarrativeOut(BaseModel):
    id: UUID
    snapshot_id: UUID
    provider: str
    model: str
    prompt_version: str
    invalid_paragraphs: int
    content_sha256: str
    created_by: UUID
    created_at: datetime


class NarrativeDetail(NarrativeOut):
    content: dict[str, Any]


def reports_router(
    store: AuthStore,
    engine: Engine,
    origin: str,
    catalog: LoadedCatalog,
    model_router: ModelRouter | None = None,
    export_template: FieldTemplate | None = None,
    export_remote: RemoteReports | None = None,
) -> APIRouter:
    router = APIRouter()
    models = model_router or ModelRouter()
    template = export_template or load_template()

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
        except OperationalError as error:
            if getattr(error.orig, "sqlstate", None) != "40001":
                raise
            # A concurrent change under REPEATABLE READ: nothing was stored; retry.
            raise refused(SnapshotRefused("concurrent_snapshot")) from None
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
            require_in_tenant(connection, "engagement", engagement_id)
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
        name: Literal[
            "report.md", "remediation.csv", "coverage.csv", "report.pdf", "report.docx"
        ],
        org_id: OrgHeader,
    ) -> Response:
        """A file rendered only from the snapshot; the same snapshot gives the same bytes."""
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_REPORTS
            ) as (connection, _, _):
                record = get_snapshot_record(connection, snapshot_id)
                text, digest = snapshot_content(connection, snapshot_id)
                released = release_of_snapshot(connection, snapshot_id)
        except SnapshotRefused as error:
            raise refused(error) from None
        release = (
            {
                "id": str(released.id),
                "approved_at": released.approved_at.isoformat(),
                "approved_by": str(released.approved_by),
                "amends_release_id": str(released.amends_release_id)
                if released.amends_release_id
                else None,
            }
            if released is not None and released.snapshot_sha256 == digest
            else None
        )
        facts = {"revision": record.revision, "content_sha256": digest}
        if name in DOCUMENTS:
            # PDF and Word are built from report.md's text, which release QA checks.
            media_type, renderer = DOCUMENTS[name]
            payload = renderer(json.loads(text), facts, release)
        else:
            media_type = EXPORTS[name][0]
            payload = render(name, json.loads(text), facts, release).encode("utf-8")
        status = "released" if release else "draft"
        stem, _, extension = name.partition(".")
        stem = f"{stem}-r{record.revision}-{status}"
        return Response(
            content=payload,
            media_type=media_type,
            headers={
                **PRIVATE_HEADERS,
                "Content-Disposition": (f'attachment; filename="{stem}.{extension}"'),
                "X-Report-Status": status,
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Snapshot-SHA256": digest,
            },
        )

    @router.post("/v1/report-snapshots/{snapshot_id}/narratives", status_code=201)
    def draft(
        request: Request, response: Response, snapshot_id: UUID, org_id: OrgHeader
    ) -> NarrativeOut:
        """Ask the local model for a draft and check every claim against the snapshot.

        The snapshot is read in one transaction and the draft written in another; the
        model call holds no database connection. Usage is recorded either way.
        """
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.CREATE_REPORT_SNAPSHOT,
                csrf_origin=origin,
            ) as (connection, _, _):
                snapshot = get_snapshot_record(connection, snapshot_id)
                text, _ = snapshot_content(connection, snapshot_id)
        except SnapshotRefused as error:
            raise refused(error) from None
        content = json.loads(text)
        if content["scope"].get("ai_processing") == "none":
            # P-01: the client did not allow any model to see this engagement's data.
            raise HTTPException(
                409,
                {
                    "detail": "the client did not allow AI processing",
                    "code": "ai_not_permitted",
                },
                headers=PRIVATE_HEADERS,
            )
        if not content["findings"]:
            raise HTTPException(
                409,
                {"detail": "nothing to narrate", "code": "no_confirmed_findings"},
                headers=PRIVATE_HEADERS,
            )
        calls: list[tuple[ModelRequest, Routed]] = []
        result = draft_narrative(
            models, content, on_call=lambda req, routed: calls.append((req, routed))
        )
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CREATE_REPORT_SNAPSHOT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            for model_request, routed in calls:
                record_usage(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    request=model_request,
                    routed=routed,
                    engagement_id=snapshot.engagement_id,
                )
            if result.outcome is not NarrativeOutcome.DRAFTED:
                stored = None
            else:
                stored = store_narrative(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    snapshot=snapshot,
                    result=result,
                )
        if stored is None:
            code = (
                "model_unavailable"
                if result.outcome is NarrativeOutcome.RULE_ONLY
                else "narrative_rejected"
            )
            # Returned, not raised, so the recorded usage commits.
            return JSONResponse(  # type: ignore[return-value]
                {"detail": {"detail": result.reason, "code": code}},
                status_code=409,
                headers=PRIVATE_HEADERS,
            )
        response.headers["Location"] = f"/v1/report-narratives/{stored.id}"
        return NarrativeOut.model_validate(stored, from_attributes=True)

    @router.get("/v1/report-snapshots/{snapshot_id}/narratives")
    def narratives(
        request: Request, response: Response, snapshot_id: UUID, org_id: OrgHeader
    ) -> list[NarrativeOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_REPORTS
        ) as (connection, _, _):
            require_in_tenant(connection, "snapshot", snapshot_id)
            return [
                NarrativeOut.model_validate(r, from_attributes=True)
                for r in list_narratives(connection, snapshot_id)
            ]

    @router.get("/v1/report-narratives/{narrative_id}")
    def narrative(
        request: Request, response: Response, narrative_id: UUID, org_id: OrgHeader
    ) -> NarrativeDetail:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_REPORTS
            ) as (connection, _, _):
                record = get_narrative_record(connection, narrative_id)
                text = narrative_content(connection, narrative_id)
        except SnapshotRefused as error:
            raise refused(error) from None
        return NarrativeDetail(
            **NarrativeOut.model_validate(record, from_attributes=True).model_dump(),
            content=json.loads(text),
        )

    @router.get("/v1/report-snapshots/{snapshot_id}/qa")
    def qa(
        request: Request,
        response: Response,
        snapshot_id: UUID,
        org_id: OrgHeader,
        narrative: UUID | None = None,
    ) -> QaOut:
        """Release checks on the snapshot's exports and, if named, one narrative draft."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_REPORTS
            ) as (connection, _, _):
                record = get_snapshot_record(connection, snapshot_id)
                text, digest = snapshot_content(connection, snapshot_id)
                draft = None
                if narrative is not None:
                    if get_narrative_record(connection, narrative).snapshot_id != (
                        snapshot_id
                    ):
                        raise SnapshotRefused("narrative_unavailable")
                    draft = json.loads(narrative_content(connection, narrative))
                content = json.loads(text)
                revoked = revoked_among(connection, cited_artifacts(content))
                withdrawn = scope_revoked(connection, snapshot_id)
        except SnapshotRefused as error:
            raise refused(error) from None
        result = check_release(
            content,
            {"revision": record.revision, "content_sha256": digest},
            draft,
            revoked,
            scope_revoked=withdrawn,
        )
        return QaOut(
            snapshot_id=snapshot_id,
            narrative_id=narrative,
            passed=result.passed,
            blockers=[IssueOut(**vars(i)) for i in result.blockers],
            warnings=[IssueOut(**vars(i)) for i in result.warnings],
        )

    @router.post("/v1/report-snapshots/{snapshot_id}/releases", status_code=201)
    def release(
        request: Request,
        response: Response,
        snapshot_id: UUID,
        body: ReleaseInput,
        org_id: OrgHeader,
    ) -> ReleaseOut:
        """A reviewer's release: refused unless the release checks pass right now."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.RELEASE_REPORT,
                csrf_origin=origin,
                isolation="REPEATABLE READ",
            ) as (connection, access, principal):
                record = get_snapshot_record(connection, snapshot_id)
                text, digest = snapshot_content(connection, snapshot_id)
                draft = None
                if body.narrative_id is not None:
                    if (
                        get_narrative_record(connection, body.narrative_id).snapshot_id
                        != snapshot_id
                    ):
                        raise ReleaseRefused("narrative_mismatch")
                    draft = json.loads(narrative_content(connection, body.narrative_id))
                content = json.loads(text)
                result = check_release(
                    content,
                    {"revision": record.revision, "content_sha256": digest},
                    draft,
                    revoked_among(connection, cited_artifacts(content)),
                    scope_revoked=scope_revoked(connection, snapshot_id),
                )
                if not result.passed:
                    blocked = JSONResponse(
                        {
                            "detail": {
                                "detail": "release checks failed",
                                "code": "qa_blocked",
                                "blockers": [vars(i) for i in result.blockers],
                            }
                        },
                        status_code=409,
                        headers=PRIVATE_HEADERS,
                    )
                    record_event(
                        connection,
                        org_id=access.org_id,
                        actor=principal.id,
                        action="report.release_denied",
                        object_type="report_snapshot",
                        object_id=snapshot_id,
                        outcome=Outcome.DENIED,
                        reason=f"qa_blocked: {len(result.blockers)} blockers",
                    )
                    return blocked  # type: ignore[return-value]
                made = release_snapshot(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    engagement_id=record.engagement_id,
                    snapshot_id=snapshot_id,
                    snapshot_sha256=digest,
                    reason=body.reason,
                    narrative_id=body.narrative_id,
                    amends_release_id=body.amends_release_id,
                )
        except SnapshotRefused as error:
            raise refused(error) from None
        except ReleaseRefused as error:
            raise HTTPException(
                RELEASE_STATUS.get(error.reason, 409),
                {"detail": "release refused", "code": error.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        return ReleaseOut.model_validate(made, from_attributes=True)

    @router.get("/v1/engagements/{engagement_id}/releases")
    def releases(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> list[ReleaseOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_REPORTS
        ) as (connection, _, _):
            require_in_tenant(connection, "engagement", engagement_id)
            return [
                ReleaseOut.model_validate(r, from_attributes=True)
                for r in list_releases(connection, engagement_id)
            ]

    @router.get("/v1/report-releases/{release_id}/export-preview")
    def export_preview(
        request: Request, response: Response, release_id: UUID, org_id: OrgHeader
    ) -> dict[str, Any]:
        """Dry run: the draft findings an export of this release would send. Sends nothing.

        Only a released snapshot is exported, so a preview starts from a release.
        """
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_REPORTS
            ) as (connection, _, _):
                released = get_release(connection, release_id)
                text, digest = snapshot_content(connection, released.snapshot_id)
                revoked = revoked_among(connection, cited_artifacts(json.loads(text)))
        except SnapshotRefused as error:
            raise refused(error) from None
        except ReleaseRefused as error:
            raise HTTPException(
                RELEASE_STATUS.get(error.reason, 409),
                {"detail": "release unavailable", "code": error.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        if digest != released.snapshot_sha256:
            raise HTTPException(
                409,
                {"detail": "snapshot changed", "code": "snapshot_changed"},
                headers=PRIVATE_HEADERS,
            )
        return {
            "release_id": str(release_id),
            **dry_run(json.loads(text), template, revoked),
        }

    def released_content(
        connection: Any, release_id: UUID
    ) -> tuple[Any, dict[str, Any]]:
        released = get_release(connection, release_id)
        text, digest = snapshot_content(connection, released.snapshot_id)
        if digest != released.snapshot_sha256:
            raise ReleaseRefused("snapshot_changed")
        return released, json.loads(text)

    @router.post("/v1/report-releases/{release_id}/exports")
    def send_export(
        request: Request,
        response: Response,
        release_id: UUID,
        body: ExportInput,
        org_id: OrgHeader,
    ) -> dict[str, Any]:
        """Send the release's draft findings; safe to retry. Nothing is published."""
        response.headers.update(PRIVATE_HEADERS)

        def transaction() -> Any:
            return organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.EXPORT_REPORT,
                csrf_origin=origin,
            )

        try:
            with transaction() as (connection, _, _):
                released, content = released_content(connection, release_id)
                revoked = revoked_among(connection, cited_artifacts(content))
        except (SnapshotRefused, ReleaseRefused) as error:
            raise HTTPException(
                404 if error.reason.endswith("unavailable") else 409,
                {"detail": "export refused", "code": error.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        preview = dry_run(content, template, revoked)
        if not preview["exportable"]:
            raise HTTPException(
                409,
                {"detail": "mapping has problems", "code": "mapping_problems"},
                headers=PRIVATE_HEADERS,
            )
        if export_remote is None:
            raise HTTPException(
                409,
                {
                    "detail": "no reporting tool is configured",
                    "code": "export_target_unconfigured",
                },
                headers=PRIVATE_HEADERS,
            )
        counts = export_findings(
            transaction,
            export_remote,
            engagement_id=released.engagement_id,
            release_id=release_id,
            project=body.project_ref,
            payloads=[f["payload"] for f in preview["findings"]],
        )
        return {
            "release_id": str(release_id),
            "project_ref": body.project_ref,
            **counts,
        }

    @router.get("/v1/report-releases/{release_id}/exports")
    def exports_list(
        request: Request, response: Response, release_id: UUID, org_id: OrgHeader
    ) -> list[dict[str, Any]]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_REPORTS
        ) as (connection, _, _):
            require_in_tenant(connection, "release", release_id)
            return export_records(connection, release_id)

    return router
