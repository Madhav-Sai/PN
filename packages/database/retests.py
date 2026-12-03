"""Retest rounds of confirmed findings (M6-17). The database enforces the rules."""

from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from packages.database.audit import record_event
from packages.database.models import Finding, Retest, RetestEvidence
from packages.domain.identity import OrganizationId, UserId


class RetestRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


MESSAGES = (
    ("only a confirmed finding", "finding_not_confirmed"),
    ("uq_retest_open", "retest_already_open"),
    ("closed retest is immutable", "retest_closed"),
    ("only to a scheduled retest", "retest_closed"),
    ("independent reviewer", "reviewer_required"),
    ("needs new evidence", "evidence_required"),
    ("observation must come", "observation_mismatch"),
    ("received after the retest", "evidence_not_new"),
    ("ck_retest_decision", "reason_required"),
    ("row-level security", "permission_denied"),
    ("foreign key", "artifact_unavailable"),
)


def _refused(error: DBAPIError) -> RetestRefused:
    text = str(error.orig)
    for needle, code in MESSAGES:
        if needle in text:
            return RetestRefused(code)
    return RetestRefused("retest_refused")


def schedule_retest(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    finding_id: UUID,
    scheduled_for: Any = None,
) -> UUID:
    finding = connection.execute(
        select(Finding.engagement_id).where(Finding.id == finding_id)
    ).one_or_none()
    if finding is None:
        raise RetestRefused("finding_unavailable")
    retest_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                insert(Retest).values(
                    id=retest_id,
                    org_id=org_id,
                    engagement_id=finding.engagement_id,
                    finding_id=finding_id,
                    round=0,  # Numbered by the database.
                    status="scheduled",
                    scheduled_for=scheduled_for,
                    requested_by=actor,
                )
            )
    except DBAPIError as error:
        raise _refused(error) from None
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.retest_scheduled",
        object_type="finding",
        object_id=finding_id,
        reason=f"retest {retest_id}",
    )
    return retest_id


def add_retest_evidence(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    retest_id: UUID,
    artifact_id: UUID,
    observation_id: UUID | None,
    locator: str,
    relation: str,
    note: str | None,
) -> UUID:
    retest = connection.execute(
        select(Retest.engagement_id).where(Retest.id == retest_id)
    ).one_or_none()
    if retest is None:
        raise RetestRefused("retest_unavailable")
    link_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                insert(RetestEvidence).values(
                    id=link_id,
                    org_id=org_id,
                    engagement_id=retest.engagement_id,
                    retest_id=retest_id,
                    artifact_id=artifact_id,
                    observation_id=observation_id,
                    locator=locator,
                    relation=relation,
                    note=note,
                    created_by=actor,
                )
            )
    except DBAPIError as error:
        raise _refused(error) from None
    return link_id


def close_retest(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    retest_id: UUID,
    disposition: str,
    reason: str,
) -> None:
    try:
        with connection.begin_nested():
            changed = connection.execute(
                update(Retest)
                .where(Retest.id == retest_id, Retest.status == "scheduled")
                .values(
                    status="completed",
                    disposition=disposition,
                    reason=reason.strip(),
                    decided_by=actor,
                )
            ).rowcount
    except DBAPIError as error:
        raise _refused(error) from None
    if changed != 1:
        exists = connection.scalar(select(Retest.status).where(Retest.id == retest_id))
        raise RetestRefused("retest_unavailable" if exists is None else "retest_closed")
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action=f"finding.retest_{disposition}",
        object_type="retest",
        object_id=retest_id,
        reason=disposition,
    )


def finding_retests(connection: Connection, finding_id: UUID) -> list[dict[str, Any]]:
    rounds = (
        connection.execute(
            select(*Retest.__table__.columns)
            .where(Retest.finding_id == finding_id)
            .order_by(Retest.round)
        )
        .mappings()
        .all()
    )
    out = []
    for row in rounds:
        evidence = (
            connection.execute(
                select(*RetestEvidence.__table__.columns)
                .where(RetestEvidence.retest_id == row["id"])
                .order_by(RetestEvidence.created_at, RetestEvidence.id)
            )
            .mappings()
            .all()
        )
        out.append({**dict(row), "evidence": [dict(e) for e in evidence]})
    return out
