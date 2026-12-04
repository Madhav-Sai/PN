"""Send a release's draft findings to a reporting tool, idempotently (M6-16).

Per finding: (1) a ledger row is written and committed before any remote call;
(2) with no remote ID yet, the remote is searched by PN finding ID first, so a retry
after a lost response adopts the existing record instead of creating another; (3)
with a remote ID, the remote's current content is compared with what we last wrote:
unchanged content is updated, content edited remotely is a conflict and is left
alone, and a remote record that disappeared needs a person. No database transaction
is open during a remote call. Nothing is ever published remotely.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from packages.database.models import ExportClaim, ExportRecord
from packages.integrations.remote_reports import (
    RemoteError,
    RemoteReports,
    payload_hash,
)

Transaction = Callable[[], AbstractContextManager[tuple[Connection, Any, Any]]]


def _ledger(
    transaction: Transaction,
    *,
    engagement_id: UUID,
    release_id: UUID,
    finding_id: UUID,
    project: str,
    digest: str,
) -> dict[str, Any]:
    with transaction() as (connection, access, principal):
        where = (
            ExportRecord.release_id == release_id,
            ExportRecord.finding_id == finding_id,
            ExportRecord.project_ref == project,
        )
        columns = select(*ExportRecord.__table__.columns)
        row = connection.execute(columns.where(*where)).mappings().first()
        if row is None:
            connection.execute(
                pg_insert(ExportRecord)
                .on_conflict_do_nothing(constraint="uq_export_record")
                .values(
                    org_id=access.org_id,
                    engagement_id=engagement_id,
                    release_id=release_id,
                    finding_id=finding_id,
                    project_ref=project,
                    state="pending",
                    payload_sha256=digest,
                    created_by=principal.id,
                )
            )
            row = connection.execute(columns.where(*where)).mappings().one()
        return dict(row)


def _last_written(
    transaction: Transaction, finding_id: UUID, project: str, remote_id: str
) -> str | None:
    """What we last wrote to this remote record, from any release's ledger row."""
    with transaction() as (connection, _, _):
        return connection.scalar(
            select(ExportRecord.remote_sha256)
            .where(
                ExportRecord.finding_id == finding_id,
                ExportRecord.project_ref == project,
                ExportRecord.remote_id == remote_id,
                ExportRecord.remote_sha256.is_not(None),
            )
            .order_by(ExportRecord.updated_at.desc())
            .limit(1)
        )


CLAIM_SECONDS = 300


def _claim(
    transaction: Transaction, engagement_id: UUID, finding_id: UUID, project: str
) -> bool:
    """Atomically take (finding, project) for this request, across all releases.

    False if another request holds it. One statement: insert the claim, or take an
    expired one; a live claim is left alone.
    """
    until = func.now() + text(f"interval '{CLAIM_SECONDS} seconds'")
    with transaction() as (connection, access, _):
        statement = (
            pg_insert(ExportClaim)
            .values(
                org_id=access.org_id,
                engagement_id=engagement_id,
                finding_id=finding_id,
                project_ref=project,
                claimed_until=until,
            )
            .on_conflict_do_update(
                index_elements=["org_id", "finding_id", "project_ref"],
                set_={"claimed_until": until},
                where=or_(
                    ExportClaim.claimed_until.is_(None),
                    ExportClaim.claimed_until < func.now(),
                ),
            )
            .returning(ExportClaim.finding_id)
        )
        return connection.execute(statement).first() is not None


def _unclaim(transaction: Transaction, finding_id: UUID, project: str) -> None:
    with transaction() as (connection, access, _):
        connection.execute(
            update(ExportClaim)
            .where(
                ExportClaim.org_id == access.org_id,
                ExportClaim.finding_id == finding_id,
                ExportClaim.project_ref == project,
            )
            .values(claimed_until=None)
        )


def _record(transaction: Transaction, record_id: UUID, **values: Any) -> None:
    with transaction() as (connection, _, _):
        connection.execute(
            update(ExportRecord)
            .where(ExportRecord.id == record_id)
            .values(**values, updated_at=func.now())
        )


def export_findings(
    transaction: Transaction,
    remote: RemoteReports,
    *,
    engagement_id: UUID,
    release_id: UUID,
    project: str,
    payloads: list[dict[str, Any]],
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for payload in payloads:
        finding_id = UUID(payload["pn_finding_id"])
        digest = payload_hash(payload)
        if not _claim(transaction, engagement_id, finding_id, project):
            # Another request (this release or another) is sending this finding to
            # this project right now; nothing is sent twice.
            state = "in_progress"
        else:
            try:
                # Read after the claim: the previous holder may have just finished.
                row = _ledger(
                    transaction,
                    engagement_id=engagement_id,
                    release_id=release_id,
                    finding_id=finding_id,
                    project=project,
                    digest=digest,
                )
                state = _send(transaction, remote, row, project, payload, digest)
            finally:
                _unclaim(transaction, finding_id, project)
        counts[state] = counts.get(state, 0) + 1
    return counts


def _send(
    transaction: Transaction,
    remote: RemoteReports,
    row: dict[str, Any],
    project: str,
    payload: dict[str, Any],
    digest: str,
) -> str:
    record = row["id"]
    try:
        remote_id = row["remote_id"]
        baseline = row["remote_sha256"]
        if remote_id is None:
            found = remote.find_by_marker(project, payload["pn_finding_id"])
            if found is None:
                made = remote.create(project, payload)
                _record(
                    transaction,
                    record,
                    remote_id=made.id,
                    state="created",
                    payload_sha256=digest,
                    remote_sha256=payload_hash(made.payload),
                    detail=None,
                )
                return "created"
            # Already there: created by us before a lost response, or by an earlier
            # release. Adopt it; what we last wrote to it is the baseline for edits.
            remote_id = found.id
            baseline = _last_written(
                transaction, row["finding_id"], project, remote_id
            ) or (digest if payload_hash(found.payload) == digest else None)
        current = remote.get(project, remote_id)
        if current is None:
            _record(
                transaction,
                record,
                remote_id=remote_id,
                state="manual",
                detail="remote record is gone; not recreated",
            )
            return "manual"
        current_hash = payload_hash(current.payload)
        if current_hash == digest:
            _record(
                transaction,
                record,
                remote_id=remote_id,
                state="unchanged",
                remote_sha256=current_hash,
                payload_sha256=digest,
                detail=None,
            )
            return "unchanged"
        if baseline is None or current_hash != baseline:
            return _conflict(
                transaction, record, remote_id, "edited on the remote side"
            )
        made = remote.update(project, remote_id, payload)
        _record(
            transaction,
            record,
            remote_id=remote_id,
            state="updated",
            payload_sha256=digest,
            remote_sha256=payload_hash(made.payload),
            detail=None,
        )
        return "updated"
    except RemoteError as error:
        _record(transaction, record, detail=f"remote error: {str(error)[:200]}")
        return "pending"
    except (TimeoutError, ConnectionError, OSError) as error:
        # H-08: a transport failure leaves the outcome unknown (the remote may have
        # committed). Record it as pending; the next attempt reconciles by the PN
        # finding ID before creating anything, so it never duplicates.
        _record(
            transaction,
            record,
            detail=f"remote unreachable: {type(error).__name__}; outcome unknown",
        )
        return "pending"


def _conflict(transaction: Transaction, record: UUID, remote_id: str, why: str) -> str:
    _record(
        transaction,
        record,
        remote_id=remote_id,
        state="conflict",
        detail=f"{why}; left as it is for a person to resolve",
    )
    return "conflict"


def export_records(connection: Connection, release_id: UUID) -> list[dict[str, Any]]:
    rows = connection.execute(
        select(
            ExportRecord.finding_id,
            ExportRecord.project_ref,
            ExportRecord.remote_id,
            ExportRecord.state,
            ExportRecord.detail,
            ExportRecord.updated_at,
        )
        .where(ExportRecord.release_id == release_id)
        .order_by(ExportRecord.project_ref, ExportRecord.finding_id)
    ).mappings()
    return [dict(row) for row in rows]
