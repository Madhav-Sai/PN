"""Release a report snapshot, or amend a release (M6-13). Append-only.

The database decides who may release (organization reviewers, as themselves) and
what is consistent (the snapshot's exact content; one first release per engagement;
an amendment names one earlier release and a newer snapshot). This module maps its
refusals to stable codes. The caller runs the release checks first.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import insert, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError, IntegrityError

from packages.database.audit import record_event
from packages.database.models import ReportRelease
from packages.domain.identity import OrganizationId, UserId


class ReleaseRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ReleaseRecord:
    id: UUID
    engagement_id: UUID
    snapshot_id: UUID
    snapshot_sha256: str
    narrative_id: UUID | None
    amends_release_id: UUID | None
    reason: str
    approved_by: UUID
    approved_at: datetime


FIELDS = (
    ReportRelease.id,
    ReportRelease.engagement_id,
    ReportRelease.snapshot_id,
    ReportRelease.snapshot_sha256,
    ReportRelease.narrative_id,
    ReportRelease.amends_release_id,
    ReportRelease.reason,
    ReportRelease.approved_by,
    ReportRelease.approved_at,
)
MESSAGES = (
    ("changes only by amendment", "already_released"),
    ("uq_report_release_first", "already_released"),
    ("already amended", "already_amended"),
    ("uq_report_release_amends_once", "already_amended"),
    ("newer snapshot", "amendment_not_newer"),
    ("draft must belong", "narrative_mismatch"),
    ("must name the snapshot", "snapshot_changed"),
    ("row-level security", "not_a_reviewer"),
)


def _code(error: DBAPIError) -> str:
    text = str(error.orig)
    for needle, code in MESSAGES:
        if needle in text:
            return code
    return "release_refused"


def release_snapshot(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    engagement_id: UUID,
    snapshot_id: UUID,
    snapshot_sha256: str,
    reason: str,
    narrative_id: UUID | None = None,
    amends_release_id: UUID | None = None,
) -> ReleaseRecord:
    release_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                insert(ReportRelease).values(
                    id=release_id,
                    org_id=org_id,
                    engagement_id=engagement_id,
                    snapshot_id=snapshot_id,
                    snapshot_sha256=snapshot_sha256,
                    narrative_id=narrative_id,
                    amends_release_id=amends_release_id,
                    reason=reason.strip(),
                    qa_passed=True,
                    approved_by=actor,
                )
            )
    except (IntegrityError, DBAPIError) as error:
        raise ReleaseRefused(_code(error)) from None
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="report.amended" if amends_release_id else "report.released",
        object_type="report_snapshot",
        object_id=snapshot_id,
        reason=f"release {release_id}"
        + (f" amends {amends_release_id}" if amends_release_id else ""),
    )
    row = connection.execute(
        select(*FIELDS).where(ReportRelease.id == release_id)
    ).one()
    return ReleaseRecord(*row)


def list_releases(connection: Connection, engagement_id: UUID) -> list[ReleaseRecord]:
    rows = connection.execute(
        select(*FIELDS)
        .where(ReportRelease.engagement_id == engagement_id)
        .order_by(ReportRelease.approved_at, ReportRelease.id)
    ).all()
    return [ReleaseRecord(*row) for row in rows]


def get_release(connection: Connection, release_id: UUID) -> ReleaseRecord:
    row = connection.execute(
        select(*FIELDS).where(ReportRelease.id == release_id)
    ).one_or_none()
    if row is None:
        raise ReleaseRefused("release_unavailable")
    return ReleaseRecord(*row)


def release_of_snapshot(
    connection: Connection, snapshot_id: UUID
) -> ReleaseRecord | None:
    """The release that names this snapshot, if any (at most one, by the chain rule)."""
    row = connection.execute(
        select(*FIELDS)
        .where(ReportRelease.snapshot_id == snapshot_id)
        .order_by(ReportRelease.approved_at.desc())
        .limit(1)
    ).one_or_none()
    return ReleaseRecord(*row) if row else None
