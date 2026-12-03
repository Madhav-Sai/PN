"""Store and read AI narrative drafts of report snapshots (M6-11). Append-only."""

import hashlib
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection

from packages.ai.narrative import PROMPT_VERSION, SCHEMA, NarrativeResult
from packages.database.audit import record_event
from packages.database.models import ReportNarrative
from packages.database.report_snapshots import (
    SnapshotRecord,
    SnapshotRefused,
    canonical,
)
from packages.domain.identity import OrganizationId, UserId


@dataclass(frozen=True)
class NarrativeRecord:
    id: UUID
    snapshot_id: UUID
    provider: str
    model: str
    prompt_version: str
    invalid_paragraphs: int
    content_sha256: str
    created_by: UUID
    created_at: datetime


FIELDS = (
    ReportNarrative.id,
    ReportNarrative.snapshot_id,
    ReportNarrative.provider,
    ReportNarrative.model,
    ReportNarrative.prompt_version,
    ReportNarrative.invalid_paragraphs,
    ReportNarrative.content_sha256,
    ReportNarrative.created_by,
    ReportNarrative.created_at,
)


def store_narrative(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    snapshot: SnapshotRecord,
    result: NarrativeResult,
) -> NarrativeRecord:
    assert result.draft is not None
    text = canonical(result.draft)
    narrative_id = uuid4()
    connection.execute(
        insert(ReportNarrative).values(
            id=narrative_id,
            org_id=org_id,
            engagement_id=snapshot.engagement_id,
            snapshot_id=snapshot.id,
            schema_version=SCHEMA,
            prompt_version=PROMPT_VERSION,
            provider=(result.provider or "unknown")[:40],
            model=(result.model or "unknown")[:120],
            invalid_paragraphs=result.invalid_paragraphs,
            content=text,
            content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            created_by=actor,
        )
    )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="report.narrative_drafted",
        object_type="report_snapshot",
        object_id=snapshot.id,
        reason=f"draft {narrative_id}: {result.invalid_paragraphs} invalid paragraphs",
    )
    return get_narrative_record(connection, narrative_id)


def get_narrative_record(connection: Connection, narrative_id: UUID) -> NarrativeRecord:
    row = connection.execute(
        select(*FIELDS).where(ReportNarrative.id == narrative_id)
    ).one_or_none()
    if row is None:
        raise SnapshotRefused("narrative_unavailable")
    return NarrativeRecord(*row)


def list_narratives(connection: Connection, snapshot_id: UUID) -> list[NarrativeRecord]:
    rows = connection.execute(
        select(*FIELDS)
        .where(ReportNarrative.snapshot_id == snapshot_id)
        .order_by(ReportNarrative.created_at.desc(), ReportNarrative.id)
        .limit(100)
    ).all()
    return [NarrativeRecord(*row) for row in rows]


def narrative_content(connection: Connection, narrative_id: UUID) -> str:
    row = connection.execute(
        select(ReportNarrative.content, ReportNarrative.content_sha256).where(
            ReportNarrative.id == narrative_id
        )
    ).one_or_none()
    if row is None:
        raise SnapshotRefused("narrative_unavailable")
    if hashlib.sha256(row.content.encode("utf-8")).hexdigest() != row.content_sha256:
        raise SnapshotRefused("narrative_integrity_failure")
    return str(row.content)
