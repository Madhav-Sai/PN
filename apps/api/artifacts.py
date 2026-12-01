"""Bounded quarantine upload and metadata reads for evidence artifacts."""

import hashlib
import io
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.artifacts import (
    ArtifactRecord,
    ArtifactUnavailable,
    EngagementNotWritable,
    get_artifact,
    store_artifact,
)
from packages.database.audit import record_denial
from packages.domain.identity import (
    ArtifactId,
    ArtifactSource,
    ArtifactState,
    EngagementId,
    UserId,
)
from packages.domain.permissions import Permission
from packages.domain.scope import Classification
from packages.domain.uploads import UploadRejection, check_content, media_type
from packages.storage.objects import ObjectStore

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


def artifacts_router(
    store: AuthStore,
    engine: Engine,
    origin: str,
    objects: ObjectStore,
    max_bytes: int,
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
    ) -> ArtifactSummary:
        response.headers.update(PRIVATE_HEADERS)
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
                    origin=ArtifactSource.UPLOAD,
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
