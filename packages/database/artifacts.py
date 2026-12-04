"""Store evidence bytes privately and expose them only through tenant-authorized metadata."""

import hashlib
import io
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import insert, select, text, update
from sqlalchemy.engine import Connection, RowMapping

from packages.database.audit import record_event
from packages.database.controls import global_stop_active
from packages.database.models import Artifact, ArtifactDerivative, Engagement
from packages.domain.identity import (
    ArtifactId,
    ArtifactSource,
    ArtifactState,
    EngagementId,
    EngagementStatus,
    OrganizationId,
    UserId,
)
from packages.domain.scope import Classification
from packages.storage.objects import IntegrityFailure, ObjectStore, StoredObject

MEDIA_TYPE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*")


class ArtifactUnavailable(Exception):
    """No artifact with this ID is visible to the caller's tenant and engagement."""


class ArtifactRevoked(ArtifactUnavailable):
    """The artifact was revoked (H-09): its content is no longer served to anyone.

    A subclass, so any handler that only knows ArtifactUnavailable still refuses."""


def usable(record: "ArtifactRecord") -> "ArtifactRecord":
    """The record, unless it was revoked."""
    if record.state is ArtifactState.REVOKED:
        raise ArtifactRevoked
    return record


class EngagementNotWritable(Exception):
    """The engagement is missing, stopped or closed, or the global stop is active."""

    def __init__(self, *, visible: bool) -> None:
        super().__init__("engagement stopped" if visible else "engagement unavailable")
        self.visible = visible


@dataclass(frozen=True)
class ArtifactRecord:
    id: ArtifactId
    org_id: OrganizationId
    engagement_id: EngagementId
    sha256: str
    size_bytes: int
    media_type: str
    object_key: str
    classification: str
    source: ArtifactSource
    display_name: str | None
    state: ArtifactState
    state_reason: str | None
    received_at: datetime
    created_by: UserId


FIELDS = tuple(getattr(Artifact, name) for name in ArtifactRecord.__dataclass_fields__)


def _record(row: RowMapping) -> ArtifactRecord:
    return ArtifactRecord(**row)


def safe_display_name(name: str | None) -> str | None:
    """A label for people only. It never names a file or object."""
    if name is None:
        return None
    base = re.split(r"[\\/]", name)[-1]
    cleaned = "".join(
        character
        for character in unicodedata.normalize("NFC", base)
        if unicodedata.category(character)[0] != "C"
    ).strip()
    return cleaned[:255] or None


def store_artifact(
    connection: Connection,
    store: ObjectStore,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    actor: UserId,
    source: BinaryIO,
    media_type: str,
    origin: ArtifactSource,
    classification: Classification,
    display_name: str | None,
    max_bytes: int,
) -> ArtifactRecord:
    """Write the bytes, then the metadata. New artifacts always start quarantined.

    If the metadata insert fails the object is deleted. A crash between the two
    steps leaves an unreferenced object, which find_orphans reports.
    """
    if not MEDIA_TYPE.fullmatch(media_type) or len(media_type) > 127:
        raise ValueError("invalid media type")
    engagement = connection.execute(
        select(Engagement.status, Engagement.stop_flag).where(
            Engagement.id == engagement_id
        )
    ).one_or_none()
    if engagement is None:
        raise EngagementNotWritable(visible=False)
    if (
        engagement.stop_flag
        or engagement.status in {EngagementStatus.STOPPED, EngagementStatus.CLOSED}
        or global_stop_active(connection)
    ):
        raise EngagementNotWritable(visible=True)

    stored: StoredObject = store.put(org_id, source, max_bytes=max_bytes)
    try:
        with connection.begin_nested():
            row = (
                connection.execute(
                    insert(Artifact)
                    .values(
                        org_id=org_id,
                        engagement_id=engagement_id,
                        sha256=stored.sha256,
                        size_bytes=stored.size,
                        media_type=media_type,
                        object_key=stored.key,
                        classification=classification.value,
                        source=origin,
                        display_name=safe_display_name(display_name),
                        created_by=actor,
                    )
                    .returning(*FIELDS)
                )
                .mappings()
                .one()
            )
            record = _record(row)
            record_event(
                connection,
                org_id=org_id,
                actor=actor,
                action="artifact.stored",
                object_type="artifact",
                object_id=record.id,
                reason=f"{origin.value}; {stored.size} bytes; sha256 {stored.sha256}",
            )
    except BaseException:
        store.delete(stored.key)
        raise
    return record


def get_artifact(connection: Connection, artifact_id: ArtifactId) -> ArtifactRecord:
    row = (
        connection.execute(select(*FIELDS).where(Artifact.id == artifact_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ArtifactUnavailable
    return _record(row)


def read_artifact(
    connection: Connection, store: ObjectStore, artifact_id: ArtifactId
) -> tuple[ArtifactRecord, bytes]:
    """Return verified bytes. Authorization is the metadata row being visible under RLS.

    Revoked content is never returned (H-09): previews, redactions, downloads,
    derivatives and imports all read through here."""
    record = usable(get_artifact(connection, artifact_id))
    data = b"".join(
        store.read_verified(
            record.object_key, sha256=record.sha256, size=record.size_bytes
        )
    )
    return record, data


def find_orphans(store: ObjectStore, referenced: Iterable[str]) -> list[str]:
    """Objects with no metadata row. Run by an operator with a view of every tenant."""
    known = set(referenced)
    return [key for key in store.keys() if key not in known]


def store_derivative(
    connection: Connection,
    store: ObjectStore,
    *,
    original: ArtifactRecord,
    data: bytes,
    media_type: str,
    tool: str,
    tool_version: str,
    reason: str,
    actor: UserId,
    details: dict[str, object] | None = None,
) -> ArtifactRecord:
    """Store a derived artifact and link it. The original is re-verified first, unchanged."""
    _, current = read_artifact(connection, store, original.id)
    if hashlib.sha256(current).hexdigest() != original.sha256:
        raise IntegrityFailure("original artifact changed")
    derived = store_artifact(
        connection,
        store,
        org_id=original.org_id,
        engagement_id=original.engagement_id,
        actor=actor,
        source=io.BytesIO(data),
        media_type=media_type,
        origin=ArtifactSource.DERIVED,
        classification=Classification(original.classification),
        display_name=f"{reason} of {original.display_name or original.id}",
        max_bytes=max(len(data), 1),
    )
    connection.execute(
        update(Artifact)
        .where(Artifact.id == derived.id)
        .values(state=ArtifactState.ACCEPTED)
    )
    connection.execute(
        insert(ArtifactDerivative).values(
            org_id=original.org_id,
            engagement_id=original.engagement_id,
            original_artifact_id=original.id,
            derived_artifact_id=derived.id,
            tool=tool,
            tool_version=tool_version,
            reason=reason,
            original_sha256=original.sha256,
            created_by=actor,
            details=details,
        )
    )
    return get_artifact(connection, derived.id)


def revoke(connection: Connection, artifact_id: UUID, reason: str) -> int:
    """Revoke the artifact and the copies derived from it (H-09, migration 0063).
    Only the engagement's lead; returns how many artifacts were revoked."""
    count: int = connection.execute(
        text("SELECT sentinel.revoke_artifact(:artifact, :reason)"),
        {"artifact": artifact_id, "reason": reason},
    ).scalar_one()
    # Observations of revoked artifacts are now hidden (0065). A service whose
    # current observation came from one falls back to its newest remaining one,
    # or to none, so older valid facts are used again (H-09 review).
    connection.execute(
        text("""
            UPDATE sentinel.services AS s
            SET current_observation_id = (
                SELECT o.id FROM sentinel.observations AS o
                WHERE o.service_id = s.id
                ORDER BY o.observed_at DESC NULLS LAST, o.created_at DESC, o.id
                LIMIT 1)
            WHERE s.engagement_id = (
                    SELECT engagement_id FROM sentinel.artifacts WHERE id = :artifact)
              AND s.current_observation_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM sentinel.observations AS v
                              WHERE v.id = s.current_observation_id)
        """),
        {"artifact": artifact_id},
    )
    return count


def revoked_among(connection: Connection, ids: Iterable[str]) -> frozenset[str]:
    """Which of these artifact IDs are revoked now."""
    wanted = []
    for value in ids:
        try:
            wanted.append(UUID(value))
        except ValueError:
            continue  # Not an artifact ID this store issued: cannot be revoked here.
    if not wanted:
        return frozenset()
    return frozenset(
        str(value)
        for value in connection.execute(
            select(Artifact.id).where(
                Artifact.id.in_(wanted), Artifact.state == ArtifactState.REVOKED
            )
        ).scalars()
    )
