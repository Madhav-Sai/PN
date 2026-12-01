"""Draft findings with affected instances and cited evidence. Drafts are never confirmed."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection

from packages.database.audit import record_event
from packages.database.models import EvidenceLink, Finding, FindingInstance
from packages.domain.identity import EngagementId, OrganizationId, UserId


@dataclass(frozen=True)
class InstanceInput:
    asset_id: UUID
    service_id: UUID | None = None


@dataclass(frozen=True)
class EvidenceInput:
    artifact_id: UUID
    locator: str
    relation: Literal["supports", "contradicts", "context"]
    observation_id: UUID | None = None
    note: str | None = None


def draft_finding(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    actor: UserId,
    origin: Literal["analyst", "model", "rule"],
    title: str,
    category: str,
    summary: str,
    instances: list[InstanceInput],
    evidence: list[EvidenceInput],
    cwe: str | None = None,
    check_id: UUID | None = None,
) -> UUID:
    """A draft with supporting evidence is a candidate; without it, it needs evidence."""
    status = (
        "candidate"
        if any(e.relation == "supports" for e in evidence)
        else "needs_evidence"
    )
    finding_id = connection.execute(
        insert(Finding)
        .values(
            org_id=org_id,
            engagement_id=engagement_id,
            title=title,
            category=category,
            summary=summary,
            cwe=cwe,
            check_id=check_id,
            origin=origin,
            created_by=actor,
        )
        .returning(Finding.id)
    ).scalar_one()
    if status == "needs_evidence":
        # Inserted as candidate by default; record the weaker state explicitly.
        connection.execute(
            update(Finding)
            .where(Finding.id == finding_id)
            .values(status="needs_evidence", revision=2)
        )
    instance_ids: dict[tuple[UUID, UUID | None], UUID] = {}
    for item in instances:
        instance_ids[(item.asset_id, item.service_id)] = connection.execute(
            insert(FindingInstance)
            .values(
                org_id=org_id,
                engagement_id=engagement_id,
                finding_id=finding_id,
                asset_id=item.asset_id,
                service_id=item.service_id,
                created_by=actor,
            )
            .returning(FindingInstance.id)
        ).scalar_one()
    for link in evidence:
        connection.execute(
            insert(EvidenceLink).values(
                org_id=org_id,
                engagement_id=engagement_id,
                finding_id=finding_id,
                artifact_id=link.artifact_id,
                observation_id=link.observation_id,
                locator=link.locator,
                relation=link.relation,
                note=link.note,
                created_by=actor,
            )
        )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.drafted",
        object_type="finding",
        object_id=finding_id,
        reason=f"{origin}; {status}; {len(instances)} instances; {len(evidence)} evidence links",
    )
    return finding_id


def finding_detail(
    connection: Connection, finding_id: UUID
) -> dict[str, object] | None:
    finding = (
        connection.execute(
            select(*Finding.__table__.columns).where(Finding.id == finding_id)
        )
        .mappings()
        .one_or_none()
    )
    if finding is None:
        return None
    instances = connection.execute(
        select(*FindingInstance.__table__.columns).where(
            FindingInstance.finding_id == finding_id
        )
    ).mappings()
    evidence = connection.execute(
        select(*EvidenceLink.__table__.columns)
        .where(EvidenceLink.finding_id == finding_id)
        .order_by(EvidenceLink.created_at, EvidenceLink.id)
    ).mappings()
    return {
        **dict(finding),
        "instances": [dict(row) for row in instances],
        "evidence": [dict(row) for row in evidence],
    }
