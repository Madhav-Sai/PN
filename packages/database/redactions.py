"""Create redacted derivatives and serve a restricted preview of them."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select, true
from sqlalchemy.engine import Connection

from packages.database.artifacts import (
    FIELDS,
    ArtifactRecord,
    ArtifactUnavailable,
    get_artifact,
    read_artifact,
    store_derivative,
    usable,
)
from packages.database.audit import Outcome, record_event
from packages.database.models import Artifact, ArtifactDerivative, ImportAttempt
from packages.domain.identity import ArtifactId, ArtifactSource, EngagementId, UserId
from packages.domain.redaction import (
    HIGH_ENTROPY,
    REDACTOR,
    VERSION,
    redact,
)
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
    original = usable(get_artifact(connection, artifact_id))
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
    # True when flagged values cannot be located: no content is returned at all.
    withheld: bool = False


# Flags that point at the exact value: the preview can replace just that run.
LOCATED_FLAGS = frozenset({"high_entropy_string"})


def must_withhold(report: dict[str, Any]) -> bool:
    """Whether the redaction report holds a flag the preview cannot locate.

    A long random run is flagged where it stands and is replaced in the preview. Any
    other flag (a secret keyword with no mask after it, an unmasked user:value@host,
    a lone carriage return, hidden characters, too many hits to list) only says that
    something near it may be a secret. Where that value sits depends on layout (the
    next line, after a blank line, before the keyword), so no window around it is
    safe: the whole preview is withheld. The report covers the whole file, so a
    keyword past the preview's cut still counts.
    """
    if report.get("unsupported"):
        return True
    return any(
        hit.get("action") == "flagged" and hit.get("kind") not in LOCATED_FLAGS
        for hit in report.get("hits", [])
    )


def restricted_preview(
    connection: Connection, store: ObjectStore, artifact_id: ArtifactId
) -> Preview | None:
    """Redacted text only, bounded, with flagged strings masked as well.

    The original is never returned here. Returns None if no redaction exists yet.
    """
    # Visibility check on the original, which must not be revoked (H-09).
    usable(get_artifact(connection, artifact_id))
    existing = _existing(connection, artifact_id)
    if existing is None:
        return None
    if must_withhold(existing.details):
        return Preview(
            existing.derived_artifact_id,
            "",
            False,
            True,
            existing.details,
            withheld=True,
        )
    _, data = read_artifact(connection, store, existing.derived_artifact_id)
    text = data.decode("utf-8")
    # Replace random-looking runs before cutting, so a run that straddles the cut
    # cannot leave a shorter, unreplaced head. Brackets keep masks out of a run.
    text = HIGH_ENTROPY.sub("[FLAGGED:review]", text)
    truncated = len(text) > PREVIEW_CHARACTERS
    text = text[:PREVIEW_CHARACTERS]
    return Preview(
        existing.derived_artifact_id,
        text,
        truncated,
        bool(existing.details.get("ambiguous")),
        existing.details,
    )


@dataclass(frozen=True)
class EvidenceEntry:
    """An original artifact and its current redacted copy, if any. No object key."""

    artifact: ArtifactRecord
    redacted_id: UUID | None
    report: dict[str, Any] | None
    # The latest import attempt (P-09 review): why evidence is still quarantined.
    last_import: dict[str, Any] | None = None


def list_evidence(
    connection: Connection,
    engagement_id: EngagementId,
    *,
    limit: int,
    offset: int,
) -> list[EvidenceEntry]:
    """Originals only, newest first. Visibility is the artifact row under RLS.

    A redaction by an older redactor version does not count: the preview would not
    serve it either, so the library shows the original as not yet redacted.
    """
    current = (
        select(ArtifactDerivative.derived_artifact_id, ArtifactDerivative.details)
        .where(
            ArtifactDerivative.original_artifact_id == Artifact.id,
            ArtifactDerivative.reason == "redaction",
            ArtifactDerivative.tool == REDACTOR,
            ArtifactDerivative.tool_version == VERSION,
        )
        .order_by(ArtifactDerivative.created_at.desc())
        .limit(1)
        .lateral("current_redaction")
    )
    attempt = (
        select(
            ImportAttempt.adapter,
            ImportAttempt.outcome,
            ImportAttempt.detail,
            ImportAttempt.created_at,
        )
        .where(ImportAttempt.artifact_id == Artifact.id)
        .order_by(ImportAttempt.created_at.desc(), ImportAttempt.id.desc())
        .limit(1)
        .lateral("last_attempt")
    )
    rows = connection.execute(
        select(
            *FIELDS,
            current.c.derived_artifact_id,
            current.c.details,
            attempt.c.adapter.label("attempt_adapter"),
            attempt.c.outcome.label("attempt_outcome"),
            attempt.c.detail.label("attempt_detail"),
            attempt.c.created_at.label("attempt_at"),
        )
        .select_from(Artifact)
        .outerjoin(current, true())
        .outerjoin(attempt, true())
        .where(
            Artifact.engagement_id == engagement_id,
            Artifact.source != ArtifactSource.DERIVED,
        )
        .order_by(Artifact.received_at.desc(), Artifact.id)
        .limit(limit)
        .offset(offset)
    ).mappings()
    entries = []
    for row in rows:
        fields = {name: row[name] for name in ArtifactRecord.__dataclass_fields__}
        entries.append(
            EvidenceEntry(
                ArtifactRecord(**fields),
                row["derived_artifact_id"],
                row["details"],
                {
                    "adapter": row["attempt_adapter"],
                    "outcome": row["attempt_outcome"],
                    "detail": row["attempt_detail"],
                    "at": row["attempt_at"],
                }
                if row["attempt_outcome"]
                else None,
            )
        )
    return entries
