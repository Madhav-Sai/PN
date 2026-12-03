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
)
from packages.database.audit import Outcome, record_event
from packages.database.models import Artifact, ArtifactDerivative
from packages.domain.identity import ArtifactId, ArtifactSource, EngagementId, UserId
from packages.domain.redaction import (
    HIGH_ENTROPY,
    REDACTOR,
    VERSION,
    Action,
    redact,
    redact_text,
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


FLAGGED_BLOCK = "[lines hidden: flagged for review]"
WITHHELD = "[preview withheld: flagged values could not be located]"


def hide_flagged_lines(text: str) -> str:
    """Hide every block of a redacted copy that still holds a flagged value.

    The copy keeps flagged values for a lead to judge. A short one (a password after
    a keyword, a community string) has no shape of its own, and its value may sit on
    a line after the keyword (a CSV row, a YAML block, a wrapped JSON value). So the
    preview hides the whole block around each flag, from the blank line before it to
    the blank line after it. The redactor is run again over the copy, where its own
    masks count as handled; a flag with no line, or a pass that cannot run, withholds
    the whole preview.
    """
    again = redact_text(text)
    if again.text is None:
        return WITHHELD
    flagged = {hit.line for hit in again.hits if hit.action is Action.FLAGGED}
    lines = text.split("\n")
    if any(not 1 <= number <= len(lines) for number in flagged):
        return WITHHELD
    hidden = [False] * len(lines)
    for number in flagged:
        first = last = number - 1
        while first > 0 and lines[first - 1].strip():
            first -= 1
        while last < len(lines) - 1 and lines[last + 1].strip():
            last += 1
        for index in range(first, last + 1):
            hidden[index] = True
    shown: list[str] = []
    for index, line in enumerate(lines):
        if not hidden[index]:
            shown.append(line)
        elif index == 0 or not hidden[index - 1]:
            shown.append(FLAGGED_BLOCK)
    # Long random runs are hidden wherever they are; brackets keep masks out of them.
    return HIGH_ENTROPY.sub("[FLAGGED:review]", "\n".join(shown))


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
    truncated = len(text) > PREVIEW_CHARACTERS
    text = text[:PREVIEW_CHARACTERS]
    if existing.details.get("flagged") or existing.details.get("ambiguous"):
        text = hide_flagged_lines(text)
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
    rows = connection.execute(
        select(*FIELDS, current.c.derived_artifact_id, current.c.details)
        .outerjoin(current, true())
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
                ArtifactRecord(**fields), row["derived_artifact_id"], row["details"]
            )
        )
    return entries
