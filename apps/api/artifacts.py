"""Bounded quarantine upload and metadata reads for evidence artifacts."""

import hashlib
import io
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError
from starlette.concurrency import run_in_threadpool

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from apps.api.errors import require_in_tenant
from packages.auth.store import AuthStore
from packages.database.artifacts import (
    ArtifactRecord,
    ArtifactRevoked,
    ArtifactUnavailable,
    EngagementNotWritable,
    get_artifact,
    revoke,
    store_artifact,
)
from packages.database.audit import record_denial, record_event
from packages.database.downloads import (
    GrantRejected,
    create_grant,
    parse_token,
    redeem_grant,
)
from packages.database.imports import (
    ImportRejected,
    ParseRunner,
    prepare_import,
    record_attempt,
    record_import,
)
from packages.database.models import Artifact, ImportAttempt
from packages.database.redactions import (
    EvidenceEntry,
    create_redaction,
    list_evidence,
    restricted_preview,
)
from packages.database.tenant import tenant_transaction
from packages.domain.compatibility import POLICIES
from packages.domain.identity import (
    ArtifactId,
    ArtifactSource,
    ArtifactState,
    EngagementId,
    OrganizationId,
    UserId,
)
from packages.domain.imports import ADAPTERS, AdapterStatus
from packages.domain.permissions import Permission, permits
from packages.domain.scope import Classification
from packages.domain.uploads import UploadRejection, check_content, media_type
from packages.storage.objects import ObjectStore, StorageError
from packages.storage.parse_jobs import ParseJobError

API_SOURCES = {ArtifactSource.UPLOAD, ArtifactSource.MANUAL}
MAX_NOTE_CHARACTERS = 100_000


class RevocationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]


class NoteInput(BaseModel):
    """An analyst note. The text is stored exactly as received, as UTF-8."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(max_length=255)] | None = None
    text: Annotated[str, Field(min_length=1, max_length=MAX_NOTE_CHARACTERS)]
    classification: Classification = Classification.CONFIDENTIAL


class ImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter: Annotated[str, StringConstraints(min_length=1, max_length=64)]


class AdapterOut(BaseModel):
    name: str
    media_types: list[str]
    verified_against: str
    notes: str
    tested_versions: list[str]


class ImportResult(BaseModel):
    artifact_id: ArtifactId
    state: ArtifactState
    adapter: str
    assets: int
    observations: int
    aliases: int
    reason: str | None
    complete: bool


class RedactionResult(BaseModel):
    original_id: ArtifactId
    derived_id: UUID | None
    report: dict[str, Any]


class PreviewResult(BaseModel):
    derived_id: UUID
    content: str
    truncated: bool
    ambiguous: bool
    report: dict[str, Any]
    # Flagged values that cannot be located: content is empty, nothing is shown.
    withheld: bool = False


class DownloadGrantResult(BaseModel):
    url: str
    expires_in_seconds: int
    sha256: str
    size_bytes: int


STATUS = {
    UploadRejection.UNSUPPORTED_TYPE: 415,
    UploadRejection.ENCODED: 415,
    UploadRejection.TOO_LARGE: 413,
}


class ArtifactSummary(BaseModel):
    """Deliberately omits the private object key."""

    id: ArtifactId
    engagement_id: EngagementId
    sha256: str
    size_bytes: int
    media_type: str
    classification: Classification
    source: ArtifactSource
    display_name: str | None
    state: ArtifactState
    state_reason: str | None
    received_at: datetime
    created_by: UserId

    @classmethod
    def of(cls, record: ArtifactRecord) -> "ArtifactSummary":
        fields = {name: getattr(record, name) for name in cls.model_fields}
        return cls.model_validate(fields)


class RedactionStatus(BaseModel):
    """Counts only. The report never carries masked values."""

    redacted_id: UUID
    masked: int
    flagged: int
    ambiguous: bool


class LastImport(BaseModel):
    """The latest import attempt: which adapter, its outcome and why (P-09)."""

    adapter: str
    outcome: str
    detail: str | None
    at: datetime


# A background import queued longer than this is reported as interrupted (the server
# stopped before it finished) and may be started again.
QUEUED_FOR = timedelta(minutes=30)
INTERRUPTED = (
    "The background import did not finish, perhaps because the server restarted. "
    "The file is still quarantined; import it again."
)


def _presented(last: dict[str, Any] | None) -> dict[str, Any] | None:
    if last and last.get("outcome") == "queued":
        if last["at"] <= datetime.now(UTC) - QUEUED_FOR:
            return {**last, "outcome": "interrupted", "detail": INTERRUPTED}
    return last


class LatestImport(BaseModel):
    state: str
    last_import: LastImport | None


class EvidenceItem(ArtifactSummary):
    """An original in the evidence library with its current redacted copy, if any."""

    redaction: RedactionStatus | None
    last_import: LastImport | None = None

    @classmethod
    def entry(cls, entry: EvidenceEntry) -> "EvidenceItem":
        summary = ArtifactSummary.of(entry.artifact).model_dump()
        redaction = None
        if entry.redacted_id is not None:
            report = entry.report or {}
            redaction = RedactionStatus(
                redacted_id=entry.redacted_id,
                masked=int(report.get("masked", 0)),
                flagged=int(report.get("flagged", 0)),
                ambiguous=bool(report.get("ambiguous")),
            )
        return cls.model_validate(
            {
                **summary,
                "redaction": redaction,
                "last_import": _presented(entry.last_import),
            }
        )


def artifacts_router(
    store: AuthStore,
    engine: Engine,
    origin: str,
    objects: ObjectStore,
    max_bytes: int,
    parse: ParseRunner | None = None,
) -> APIRouter:
    router = APIRouter()

    def authorize(request: Request, org_id: OrgHeader) -> None:
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.UPLOAD_ARTIFACT,
            csrf_origin=origin,
        ):
            pass

    @router.post("/v1/engagements/{engagement_id}/artifacts", status_code=201)
    async def upload(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
        artifact_name: Annotated[
            str | None, Header(alias="X-Artifact-Name", max_length=1024)
        ] = None,
        classification: Annotated[
            Classification, Header(alias="X-Artifact-Classification")
        ] = Classification.CONFIDENTIAL,
        origin_header: Annotated[
            ArtifactSource, Header(alias="X-Artifact-Source")
        ] = ArtifactSource.UPLOAD,
    ) -> ArtifactSummary:
        response.headers.update(PRIVATE_HEADERS)
        if origin_header not in API_SOURCES:
            raise HTTPException(
                422,
                {"detail": "invalid request", "code": "validation_error"},
                headers=PRIVATE_HEADERS,
            )
        # Identity, CSRF and role are checked before a single body byte is read.
        await run_in_threadpool(authorize, request, org_id)

        declared = media_type(request.headers.get("content-type"))
        payload = bytearray()
        rejection: UploadRejection | None = None
        if request.headers.get("content-encoding", "identity").lower() != "identity":
            rejection = UploadRejection.ENCODED
        elif declared is None or check_content(declared, b"x") is (
            UploadRejection.UNSUPPORTED_TYPE
        ):
            rejection = UploadRejection.UNSUPPORTED_TYPE
        else:
            length = request.headers.get("content-length")
            if length is not None and (not length.isdigit() or int(length) > max_bytes):
                rejection = UploadRejection.TOO_LARGE
            else:
                async for chunk in request.stream():
                    payload.extend(chunk)
                    if len(payload) > max_bytes:
                        rejection = UploadRejection.TOO_LARGE
                        break
                if rejection is None and declared is not None:
                    rejection = check_content(declared, bytes(payload))

        if rejection is not None:
            await run_in_threadpool(
                reject, request, org_id, engagement_id, rejection, payload
            )
            raise HTTPException(
                STATUS.get(rejection, 422),
                {"detail": "upload rejected", "code": rejection.value},
                headers=PRIVATE_HEADERS,
            )
        assert declared is not None
        record = await run_in_threadpool(
            persist,
            request,
            org_id,
            engagement_id,
            bytes(payload),
            declared,
            classification,
            artifact_name,
            origin_header,
        )
        response.headers["Location"] = f"/v1/artifacts/{record.id}"
        return ArtifactSummary.of(record)

    def reject(
        request: Request,
        org_id: OrgHeader,
        engagement_id: EngagementId,
        rejection: UploadRejection,
        payload: bytearray,
    ) -> None:
        """Audit the rejection with size and hash only. Rejected bytes are never kept."""
        with organization_access(
            request, store, engine, org_id, Permission.UPLOAD_ARTIFACT
        ) as (_, access, principal):
            pass
        digest = hashlib.sha256(payload).hexdigest() if payload else "none"
        record_denial(
            engine,
            org_id=access.org_id,
            actor=principal.id,
            action="artifact.rejected",
            object_type="engagement",
            object_id=engagement_id,
            reason=f"{rejection.value}; {len(payload)} bytes read; sha256 {digest}",
        )

    def persist(
        request: Request,
        org_id: OrgHeader,
        engagement_id: EngagementId,
        payload: bytes,
        declared: str,
        classification: Classification,
        artifact_name: str | None,
        origin_kind: ArtifactSource,
    ) -> ArtifactRecord:
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.UPLOAD_ARTIFACT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            try:
                return store_artifact(
                    connection,
                    objects,
                    org_id=access.org_id,
                    engagement_id=engagement_id,
                    actor=principal.id,
                    source=io.BytesIO(payload),
                    media_type=declared,
                    origin=origin_kind,
                    classification=classification,
                    display_name=artifact_name,
                    max_bytes=max_bytes,
                )
            except EngagementNotWritable as blocked:
                raise HTTPException(
                    409 if blocked.visible else 404,
                    "engagement is stopped"
                    if blocked.visible
                    else "engagement unavailable",
                    headers=PRIVATE_HEADERS,
                ) from None

    @router.post("/v1/engagements/{engagement_id}/notes", status_code=201)
    def note(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        body: NoteInput,
        org_id: OrgHeader,
    ) -> ArtifactSummary:
        """Store an analyst note as a manual text artifact, byte-for-byte."""
        response.headers.update(PRIVATE_HEADERS)
        payload = body.text.encode("utf-8")
        if len(payload) > max_bytes:
            raise HTTPException(
                413,
                {"detail": "upload rejected", "code": "payload_too_large"},
                headers=PRIVATE_HEADERS,
            )
        rejection = check_content("text/plain", payload)
        if rejection is not None:
            raise HTTPException(
                422,
                {"detail": "upload rejected", "code": rejection.value},
                headers=PRIVATE_HEADERS,
            )
        record = persist(
            request,
            org_id,
            engagement_id,
            payload,
            "text/plain",
            body.classification,
            body.title,
            ArtifactSource.MANUAL,
        )
        response.headers["Location"] = f"/v1/artifacts/{record.id}"
        return ArtifactSummary.of(record)

    @router.get("/v1/import-adapters")
    def adapters(
        request: Request, response: Response, org_id: OrgHeader
    ) -> list[AdapterOut]:
        """The enabled importers, so the interface offers only those that accept a
        file's type, with what each was checked against (P-09)."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ARTIFACT
        ):
            pass
        return [
            AdapterOut(
                name=adapter.name,
                media_types=sorted(adapter.media_types),
                verified_against=adapter.verified_against,
                notes=adapter.notes,
                tested_versions=sorted(policy.tested) if policy else [],
            )
            for adapter in ADAPTERS.values()
            if adapter.status is AdapterStatus.ENABLED
            for policy in [POLICIES.get(adapter.name)]
        ]

    def import_errors(run: Callable[[], Any]) -> Any:
        """The HTTP meaning of an import refusal, for both import endpoints."""
        try:
            return run()
        except ArtifactUnavailable:
            raise HTTPException(
                404, "artifact unavailable", headers=PRIVATE_HEADERS
            ) from None
        except ImportRejected as rejected:
            raise HTTPException(
                409,
                {"detail": "import refused", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        except EngagementNotWritable as blocked:
            raise HTTPException(
                409 if blocked.visible else 404,
                "engagement is stopped"
                if blocked.visible
                else "engagement unavailable",
                headers=PRIVATE_HEADERS,
            ) from None
        except StorageError:
            raise HTTPException(
                409,
                {"detail": "import refused", "code": "artifact_integrity_failure"},
                headers=PRIVATE_HEADERS,
            ) from None

    def parse_and_record(
        access: Callable[[], Any],
        artifact: Any,
        adapter: Any,
        data: bytes,
        actor: UserId,
    ) -> Any:
        """Parse outside any transaction, then record the result. A parser outage is
        recorded as an attempt and leaves the artifact quarantined."""
        assert parse is not None
        try:
            result = parse(adapter.parser, data)
        except ParseJobError as unavailable:
            with access() as connection:
                record_attempt(
                    connection,
                    artifact=artifact,
                    adapter=adapter,
                    outcome="unavailable",
                    actor=actor,
                    detail=str(unavailable),
                )
            raise
        with access() as connection:
            return record_import(
                connection,
                artifact_id=artifact.id,
                adapter=adapter,
                result=result,
                actor=actor,
                store=objects,
            )

    def request_access(request: Request, org_id: OrganizationId) -> Callable[[], Any]:
        @contextmanager
        def access() -> Iterator[Connection]:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.IMPORT_ARTIFACT,
                csrf_origin=origin,
            ) as (connection, _, _):
                yield connection

        return access

    def background_access(actor: UserId, org_id: OrganizationId) -> Callable[[], Any]:
        """The member's tenant context without a request; the role is checked again,
        so a member removed meanwhile cannot finish an import."""

        @contextmanager
        def access() -> Iterator[Connection]:
            with tenant_transaction(engine, actor, org_id) as (connection, member):
                if not permits(member.role, Permission.IMPORT_ARTIFACT):
                    raise ImportRejected("permission_withdrawn")
                yield connection

        return access

    def start(
        request: Request, org_id: OrganizationId, artifact_id: ArtifactId, name: str
    ) -> tuple[Any, Any, bytes, UserId]:
        if parse is None:
            raise HTTPException(503, "parser unavailable", headers=PRIVATE_HEADERS)
        # H-07: imports add rows and spool files; pause them with uploads.
        objects.require_capacity()
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.IMPORT_ARTIFACT,
            csrf_origin=origin,
        ) as (connection, _, principal):
            artifact, adapter, data = prepare_import(
                connection, objects, artifact_id, name
            )
        return artifact, adapter, data, principal.id

    @router.post("/v1/artifacts/{artifact_id}/imports")
    def run_import(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        body: ImportInput,
        org_id: OrgHeader,
    ) -> ImportResult:
        """Parse a quarantined artifact in the isolated worker and record its inventory."""
        response.headers.update(PRIVATE_HEADERS)

        def run() -> Any:
            artifact, adapter, data, actor = start(
                request, org_id, artifact_id, body.adapter
            )
            try:
                return parse_and_record(
                    request_access(request, org_id), artifact, adapter, data, actor
                )
            except ParseJobError:
                raise HTTPException(
                    503,
                    "parser unavailable; artifact left quarantined",
                    headers=PRIVATE_HEADERS,
                ) from None

        summary = import_errors(run)
        return ImportResult.model_validate(summary, from_attributes=True)

    @router.get("/v1/artifacts/{artifact_id}/imports/latest")
    def latest_import(
        request: Request, response: Response, artifact_id: ArtifactId, org_id: OrgHeader
    ) -> LatestImport:
        """The artifact's state and latest import attempt, for following a background
        import. Row security decides visibility, as for the evidence list."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ARTIFACT
        ) as (connection, _, _):
            state = connection.scalar(
                select(Artifact.state).where(Artifact.id == artifact_id)
            )
            if state is None:
                raise HTTPException(
                    404, "artifact unavailable", headers=PRIVATE_HEADERS
                )
            row = connection.execute(
                select(
                    ImportAttempt.adapter,
                    ImportAttempt.outcome,
                    ImportAttempt.detail,
                    ImportAttempt.created_at.label("at"),
                )
                .where(ImportAttempt.artifact_id == artifact_id)
                .order_by(ImportAttempt.created_at.desc(), ImportAttempt.id.desc())
                .limit(1)
            ).first()
        last = _presented(dict(row._mapping)) if row is not None else None
        return LatestImport(
            state=str(state.value if hasattr(state, "value") else state),
            last_import=LastImport.model_validate(last) if last else None,
        )

    @router.post("/v1/artifacts/{artifact_id}/imports/background", status_code=202)
    def queue_import(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        body: ImportInput,
        org_id: OrgHeader,
        tasks: BackgroundTasks,
    ) -> dict[str, str]:
        """For large files: check and queue now, parse after the response. The outcome
        appears as the artifact's last import; a queued import that never finishes is
        reported as interrupted, and the file stays quarantined for another try.
        Nothing locks the file meanwhile: if two imports race, record_import's row
        lock lets one win and the other's refusal is not recorded over it."""
        response.headers.update(PRIVATE_HEADERS)

        def run() -> tuple[Any, Any, bytes, UserId]:
            artifact, adapter, data, actor = start(
                request, org_id, artifact_id, body.adapter
            )
            with request_access(request, org_id)() as connection:
                record_attempt(
                    connection,
                    artifact=artifact,
                    adapter=adapter,
                    outcome="queued",
                    actor=actor,
                )
            return artifact, adapter, data, actor

        artifact, adapter, data, actor = import_errors(run)

        def finish() -> None:
            access = background_access(actor, org_id)
            try:
                parse_and_record(access, artifact, adapter, data, actor)
            except ParseJobError:
                pass  # Already recorded as unavailable.
            except ImportRejected as rejected:
                # Another import of this file finished first (the artifact row lock
                # in record_import lets only one win): its outcome is the record.
                if rejected.reason != "artifact_accepted":
                    record_failure(rejected.reason)
            except Exception as failure:  # noqa: BLE001 - recorded, never raised.
                record_failure(getattr(failure, "reason", type(failure).__name__))

        def record_failure(reason: str) -> None:
            """Recorded in the member's tenant context without the role check, so a
            member whose role changed mid-parse still closes their queued attempt.
            If even that is refused, the attempt stays queued and is shown as
            interrupted later; it never blocks another import."""
            try:
                with tenant_transaction(engine, actor, org_id) as (connection, _):
                    record_attempt(
                        connection,
                        artifact=artifact,
                        adapter=adapter,
                        outcome="failed",
                        actor=actor,
                        detail=str(reason),
                    )
            except Exception:  # noqa: BLE001
                pass

        tasks.add_task(finish)
        return {"status": "queued", "artifact_id": str(artifact.id)}

    @router.post("/v1/artifacts/{artifact_id}/revocation")
    def revocation(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        body: RevocationInput,
        org_id: OrgHeader,
    ) -> dict[str, object]:
        """Revoke evidence (H-09): never usable again. Findings that cite it are
        flagged, release QA blocks snapshots that cite it, and export skips them.
        Snapshots already taken are unchanged. Lead of the engagement only."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.REVOKE_ARTIFACT,
                csrf_origin=origin,
            ) as (connection, access, principal):
                try:
                    with connection.begin_nested():
                        count = revoke(connection, artifact_id, body.reason)
                except DBAPIError as error:
                    code = str(getattr(error, "orig", error)).split("\n")[0].strip()
                    status = {
                        "artifact_unavailable": 404,
                        "artifact_already_revoked": 409,
                        "artifact_rejected": 409,
                    }.get(code)
                    if status is None:
                        raise
                    raise HTTPException(
                        status,
                        {"detail": code.replace("_", " "), "code": code},
                        headers=PRIVATE_HEADERS,
                    ) from None
                record_event(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    action="artifact.revoked",
                    object_type="artifact",
                    object_id=artifact_id,
                    reason=body.reason,
                )
        except ArtifactUnavailable:
            raise HTTPException(
                404, "artifact unavailable", headers=PRIVATE_HEADERS
            ) from None
        return {"artifact_id": str(artifact_id), "revoked": count}

    @router.post("/v1/artifacts/{artifact_id}/redactions")
    def redaction(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        org_id: OrgHeader,
    ) -> RedactionResult:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.REDACT_ARTIFACT,
                csrf_origin=origin,
            ) as (connection, _, principal):
                outcome = create_redaction(
                    connection, objects, artifact_id, principal.id
                )
        except ArtifactRevoked:
            raise HTTPException(
                409,
                {"detail": "the evidence was revoked", "code": "evidence_revoked"},
                headers=PRIVATE_HEADERS,
            ) from None
        except ArtifactUnavailable:
            raise HTTPException(
                404, "artifact unavailable", headers=PRIVATE_HEADERS
            ) from None
        except StorageError:
            raise HTTPException(
                409,
                {"detail": "redaction refused", "code": "artifact_integrity_failure"},
                headers=PRIVATE_HEADERS,
            ) from None
        return RedactionResult.model_validate(outcome, from_attributes=True)

    @router.get("/v1/artifacts/{artifact_id}/preview")
    def preview(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        org_id: OrgHeader,
    ) -> PreviewResult:
        """Only redacted text is ever previewed. The original is not returned here."""
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request, store, engine, org_id, Permission.READ_ARTIFACT
            ) as (connection, _, _):
                result = restricted_preview(connection, objects, artifact_id)
        except ArtifactRevoked:
            raise HTTPException(
                409,
                {"detail": "the evidence was revoked", "code": "evidence_revoked"},
                headers=PRIVATE_HEADERS,
            ) from None
        except ArtifactUnavailable:
            raise HTTPException(
                404, "artifact unavailable", headers=PRIVATE_HEADERS
            ) from None
        except StorageError:
            raise HTTPException(
                409, "redacted copy failed verification", headers=PRIVATE_HEADERS
            ) from None
        if result is None:
            raise HTTPException(
                409,
                {"detail": "no redacted copy", "code": "redaction_required"},
                headers=PRIVATE_HEADERS,
            )
        return PreviewResult.model_validate(result, from_attributes=True)

    @router.post("/v1/artifacts/{artifact_id}/download-grants", status_code=201)
    def grant(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        org_id: OrgHeader,
    ) -> DownloadGrantResult:
        response.headers.update(PRIVATE_HEADERS)
        try:
            with organization_access(
                request,
                store,
                engine,
                org_id,
                Permission.DOWNLOAD_ARTIFACT,
                csrf_origin=origin,
            ) as (connection, access, principal):
                token, artifact = create_grant(
                    connection,
                    org_id=access.org_id,
                    artifact_id=artifact_id,
                    user=principal.id,
                )
        except ArtifactRevoked:
            raise HTTPException(
                409,
                {"detail": "the evidence was revoked", "code": "evidence_revoked"},
                headers=PRIVATE_HEADERS,
            ) from None
        except ArtifactUnavailable:
            raise HTTPException(
                404, "artifact unavailable", headers=PRIVATE_HEADERS
            ) from None
        return DownloadGrantResult(
            url=f"/v1/artifact-downloads/{token}",
            expires_in_seconds=300,
            sha256=artifact.sha256,
            size_bytes=artifact.size_bytes,
        )

    @router.get("/v1/artifact-downloads/{token}")
    def download(request: Request, token: str) -> Response:
        """Single use, same user only, re-authorized now; never rendered by the browser."""
        try:
            org_id, secret = parse_token(token)
            with organization_access(
                request, store, engine, org_id, Permission.DOWNLOAD_ARTIFACT
            ) as (connection, _, principal):
                artifact, data = redeem_grant(
                    connection, objects, secret=secret, user=principal.id
                )
        except GrantRejected as rejected:
            raise HTTPException(
                404 if rejected.reason == "grant_invalid" else 410,
                {"detail": "download unavailable", "code": rejected.reason},
                headers=PRIVATE_HEADERS,
            ) from None
        except ArtifactRevoked:
            raise HTTPException(
                409,
                {"detail": "the evidence was revoked", "code": "evidence_revoked"},
                headers=PRIVATE_HEADERS,
            ) from None
        except ArtifactUnavailable:
            raise HTTPException(
                404, "artifact unavailable", headers=PRIVATE_HEADERS
            ) from None
        except StorageError:
            raise HTTPException(
                409, "artifact failed integrity verification", headers=PRIVATE_HEADERS
            ) from None
        return Response(
            content=data,
            media_type="application/octet-stream",
            headers={
                **PRIVATE_HEADERS,
                "Content-Disposition": f'attachment; filename="artifact-{artifact.id}"',
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Artifact-SHA256": artifact.sha256,
                "X-Artifact-Media-Type": artifact.media_type,
            },
        )

    @router.get("/v1/engagements/{engagement_id}/artifacts")
    def library(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    ) -> list[EvidenceItem]:
        """Originals with their redaction status. Content is reached only by preview."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ARTIFACT
        ) as (connection, _, _):
            require_in_tenant(connection, "engagement", engagement_id)
            entries = list_evidence(
                connection, engagement_id, limit=limit, offset=offset
            )
        return [EvidenceItem.entry(entry) for entry in entries]

    @router.get("/v1/artifacts/{artifact_id}")
    def metadata(
        request: Request,
        response: Response,
        artifact_id: ArtifactId,
        org_id: OrgHeader,
    ) -> ArtifactSummary:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_ARTIFACT
        ) as (connection, _, _):
            try:
                return ArtifactSummary.of(get_artifact(connection, artifact_id))
            except ArtifactUnavailable:
                raise HTTPException(
                    404, "artifact unavailable", headers=PRIVATE_HEADERS
                ) from None

    return router
