"""Draft findings with affected instances and cited evidence. Drafts are never confirmed."""

from collections import Counter
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection

from packages.database.audit import record_event
from packages.database.inventory import service_labels
from packages.database.models import (
    AdvisoryMatch,
    EvidenceLink,
    Finding,
    FindingInstance,
    Observation,
)
from packages.domain.advisories import Advisory, Basis, assess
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
    uncertainty: Literal["low", "medium", "high", "unknown"] = "unknown",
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
            uncertainty=uncertainty,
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
    evidence_rows = [dict(row) for row in evidence]
    instance_rows = [dict(row) for row in instances]
    relations = Counter(row["relation"] for row in evidence_rows)
    # Every service label disagreement on an affected service is shown as well.
    label_conflicts = []
    for instance in instance_rows:
        if instance["service_id"] is None:
            continue
        labels = service_labels(connection, instance["service_id"])
        if len(labels) > 1:
            label_conflicts.append(
                {
                    "service_id": instance["service_id"],
                    "labels": [
                        {
                            "name": label.name,
                            "product": label.product,
                            "version": label.version,
                        }
                        for label in labels
                    ],
                }
            )
    advisory_bases = sorted(
        {
            row.basis
            for row in connection.execute(
                select(AdvisoryMatch.basis).where(
                    AdvisoryMatch.finding_id == finding_id
                )
            )
        }
    )
    return {
        **dict(finding),
        "instances": instance_rows,
        "evidence": evidence_rows,
        "conflicts": {
            "supporting": relations["supports"],
            "contradicting": relations["contradicts"],
            "contradictions": [
                row for row in evidence_rows if row["relation"] == "contradicts"
            ],
            "service_label_conflicts": label_conflicts,
            "advisory_bases": advisory_bases,
            "has_conflicts": bool(
                relations["contradicts"] or label_conflicts or len(advisory_bases) > 1
            ),
        },
    }


def service_evidence(
    connection: Connection, service_id: UUID
) -> tuple[str | None, str | None, dict[str, object]]:
    """Product, version and configuration gathered from every observation of a service."""
    product = version = None
    configuration: dict[str, object] = {}
    rows = connection.execute(
        select(Observation.service, Observation.attributes)
        .where(Observation.service_id == service_id)
        .order_by(Observation.observed_at.nulls_first(), Observation.id)
    )
    for row in rows:
        service = row.service or {}
        attributes = row.attributes or {}
        if service.get("product"):
            product, version = service["product"], service.get("version")
        label = attributes.get("version_label")
        if isinstance(label, str) and label.strip():
            parts = label.strip().rsplit(" ", 1)
            if len(parts) == 2:
                product, version = parts
        for key, value in (attributes.get("configuration") or {}).items():
            configuration[key] = value
    return product, version, configuration


def link_advisory(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    finding_id: UUID,
    service_id: UUID,
    advisory: Advisory,
    actor: UserId,
) -> Basis:
    """Record how an advisory relates to a service. The basis is computed, never supplied."""
    product, version, configuration = service_evidence(connection, service_id)
    basis = assess(
        advisory, product=product, version=version, configuration=configuration
    )
    connection.execute(
        insert(AdvisoryMatch).values(
            org_id=org_id,
            engagement_id=engagement_id,
            finding_id=finding_id,
            service_id=service_id,
            advisory_id=advisory.id,
            advisory_version=advisory.version,
            basis=basis.value,
            observed_product=product,
            observed_version=version,
            created_by=actor,
        )
    )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.advisory_matched",
        object_type="finding",
        object_id=finding_id,
        reason=f"{advisory.id} v{advisory.version}: {basis.value}",
    )
    return basis
