"""Create redacted derivatives and serve a restricted preview of them."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Connection

from packages.database.artifacts import (
    ArtifactUnavailable,
    get_artifact,
    read_artifact,
    store_derivative,
)
from packages.database.audit import Outcome, record_event
from packages.database.models import ArtifactDerivative
from packages.domain.identity import ArtifactId, ArtifactSource, UserId
from packages.domain.redaction import HIGH_ENTROPY, REDACTOR, VERSION, redact
from packages.storage.objects import ObjectStore

PREVIEW_CHARACTERS = 64 * 1024


@dataclass(frozen=True)
class RedactionOutcome:
    original_id: ArtifactId
    derived_id: UUID | None
    report: dict[str, Any]


def _existing(connection: Connection, artifact_id: ArtifactId) -> Any:
    return connection.execute(
        select(ArtifactDerivative.derived_artifact_id, ArtifactDerivative.details)
        .where(
            ArtifactDerivative.original_artifact_id == artifact_id,
            ArtifactDerivative.reason == "redaction",
            ArtifactDerivative.tool == REDACTOR,
            ArtifactDerivative.tool_version == VERSION,
        )
        .order_by(ArtifactDerivative.created_at.desc())
        .limit(1)
    ).one_or_none()


def create_redaction(
    connection: Connection, store: ObjectStore, artifact_id: ArtifactId, actor: UserId
) -> RedactionOutcome:
    """Idempotent per redactor version. Unsupported content gets a report and no copy."""
    original = get_artifact(connection, artifact_id)
    if original.source is ArtifactSource.DERIVED:
        raise ArtifactUnavailable  # Redact originals; derivatives are already outputs.
    existing = _existing(connection, artifact_id)
    if existing is not None:
        return RedactionOutcome(
            original.id, existing.derived_artifact_id, existing.details
        )

    _, data = read_artifact(connection, store, artifact_id)
    result = redact(data, original.media_type)
    report = result.report()
    derived_id = None
    if result.text is not None:
        derived = store_derivative(
            connection,
            store,
            original=original,
            data=result.text.encode("utf-8"),
            media_type="text/plain",
            tool=REDACTOR,
            tool_version=VERSION,
            reason="redaction",
            actor=actor,
            details=report,
        )
        derived_id = derived.id
    record_event(
        connection,
        org_id=original.org_id,
        actor=actor,
        action="artifact.redacted",
        object_type="artifact",
        object_id=original.id,
        outcome=Outcome.SUCCESS if derived_id else Outcome.FAILED,
        reason=(
            f"masked {report['masked']}, flagged {report['flagged']}, "
            f"ambiguous {report['ambiguous']}, unsupported {report['unsupported']}"
        ),
    )
    return RedactionOutcome(original.id, derived_id, report)


@dataclass(frozen=True)
class Preview:
    derived_id: UUID
    content: str
    truncated: bool
    ambiguous: bool
    report: dict[str, Any]


def restricted_preview(
    connection: Connection, store: ObjectStore, artifact_id: ArtifactId
) -> Preview | None:
    """Redacted text only, bounded, with flagged strings masked as well.

    The original is never returned here. Returns None if no redaction exists yet.
    """
    get_artifact(connection, artifact_id)  # Visibility check on the original.
    existing = _existing(connection, artifact_id)
    if existing is None:
        return None
    _, data = read_artifact(connection, store, existing.derived_artifact_id)
    text = data.decode("utf-8")
    if existing.details.get("flagged"):
        # A mask ([REDACTED:kind]) is never part of such a run: brackets break it.
        text = HIGH_ENTROPY.sub("[FLAGGED:review]", text)
    return Preview(
        existing.derived_artifact_id,
        text[:PREVIEW_CHARACTERS],
        len(text) > PREVIEW_CHARACTERS,
        bool(existing.details.get("ambiguous")),
        existing.details,
    )
