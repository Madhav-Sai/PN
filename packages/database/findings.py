"""Draft findings with affected instances and cited evidence. Drafts are never confirmed."""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from packages.database.audit import record_event
from packages.database.inventory import service_labels
from packages.database.models import (
    AdvisoryMatch,
    Artifact,
    EvidenceLink,
    Finding,
    FindingBusinessContext,
    FindingInstance,
    FindingRevision,
    FindingValidation,
    Observation,
)
from packages.domain.advisories import Advisory, Basis, assess
from packages.domain.business import RULE_VERSION, priority
from packages.domain.cvss import CALCULATOR, base_score
from packages.domain.identity import EngagementId, OrganizationId, UserId
from packages.domain.provenance import evidence_provenance, finding_provenance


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
    # H-09: evidence revoked since it was linked is flagged on the finding.
    revoked = {
        artifact
        for (artifact,) in connection.execute(
            select(Artifact.id).where(
                Artifact.id.in_([row["artifact_id"] for row in evidence_rows]),
                Artifact.state == "revoked",
            )
        )
    }
    # P-02: each item's source and original times, computed from stored facts.
    facts = {
        row.id: row
        for row in connection.execute(
            select(Artifact.id, Artifact.source, Artifact.received_at).where(
                Artifact.id.in_([row["artifact_id"] for row in evidence_rows])
            )
        )
    }
    observed = dict(
        connection.execute(
            select(Observation.id, Observation.observed_at).where(
                Observation.id.in_(
                    [r["observation_id"] for r in evidence_rows if r["observation_id"]]
                )
            )
        ).all()
    )
    for row in evidence_rows:
        row["revoked"] = row["artifact_id"] in revoked
        fact = facts.get(row["artifact_id"])
        row["provenance"] = evidence_provenance(
            fact.source if fact else "upload", row["observation_id"]
        ).value
        row["received_at"] = fact.received_at if fact else None
        row["observed_at"] = observed.get(row["observation_id"])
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
        "provenance": finding_provenance(finding["origin"]).value,
        "validations": validations(connection, finding_id),
        # P-08: business priority, separate from CVSS; unknown without context.
        "business": business_context(
            connection, finding_id, finding.get("cvss_severity") or "unscored"
        ),
        "instances": instance_rows,
        "evidence": evidence_rows,
        "evidence_revoked": bool(revoked),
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


def _tokens(title: str) -> set[str]:
    return {
        word for word in re.findall(r"[a-z0-9]+", title.casefold()) if len(word) > 2
    }


@dataclass(frozen=True)
class Suggestion:
    finding_id: UUID
    score: float
    reasons: tuple[str, ...]


def suggest_duplicates(connection: Connection, finding_id: UUID) -> list[Suggestion]:
    """Deterministic similarity within the same engagement; a human decides any merge."""
    source = connection.execute(
        select(Finding).where(Finding.id == finding_id)
    ).one_or_none()
    if source is None:
        return []

    def targets(fid: UUID) -> set[tuple[UUID, UUID | None]]:
        return {
            (row.asset_id, row.service_id)
            for row in connection.execute(
                select(FindingInstance.asset_id, FindingInstance.service_id).where(
                    FindingInstance.finding_id == fid
                )
            )
        }

    source_targets = targets(finding_id)
    suggestions = []
    for other in connection.execute(
        select(Finding).where(
            Finding.engagement_id == source.engagement_id,
            Finding.id != finding_id,
            Finding.status.notin_(("duplicate", "rejected")),
        )
    ):
        reasons, score = [], 0.0
        if other.category == source.category:
            reasons.append("same_category")
            score += 0.2
        if source.cwe and other.cwe == source.cwe:
            reasons.append("same_cwe")
            score += 0.2
        if source.check_id and other.check_id == source.check_id:
            reasons.append("same_check")
            score += 0.2
        if source_targets & targets(other.id):
            reasons.append("shared_affected_target")
            score += 0.2
        a, b = _tokens(source.title), _tokens(other.title)
        similarity = len(a & b) / len(a | b) if a | b else 0.0
        if similarity >= 0.5:
            reasons.append("similar_title")
            score += 0.2 * similarity
        if score >= 0.4:
            suggestions.append(Suggestion(other.id, round(score, 3), tuple(reasons)))
    return sorted(suggestions, key=lambda s: (-s.score, str(s.finding_id)))


class MergeRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def merge_duplicate(
    connection: Connection,
    *,
    org_id: OrganizationId,
    source_id: UUID,
    target_id: UUID,
    expected_revision: int,
    reason: str,
    actor: UserId,
) -> None:
    """Mark source a duplicate of target and copy its instances and evidence forward.

    Nothing on the source is deleted or rewritten: its own instance and evidence rows
    remain as history, and the target receives new rows that name where they came from.
    """
    if len(reason.strip()) < 10:
        raise MergeRejected("reason_required")
    rows = {
        row.id: row
        for row in connection.execute(
            select(Finding.id, Finding.engagement_id, Finding.status, Finding.revision)
            .where(Finding.id.in_((source_id, target_id)))
            .with_for_update()
        )
    }
    if source_id not in rows or target_id not in rows or source_id == target_id:
        raise MergeRejected("finding_unavailable")
    source, target = rows[source_id], rows[target_id]
    if source.engagement_id != target.engagement_id:
        raise MergeRejected("different_engagement")
    if source.revision != expected_revision:
        raise MergeRejected("stale_revision")
    if source.status in ("duplicate", "rejected") or target.status in (
        "duplicate",
        "rejected",
    ):
        raise MergeRejected("finding_closed")

    existing = {
        (row.asset_id, row.service_id)
        for row in connection.execute(
            select(FindingInstance.asset_id, FindingInstance.service_id).where(
                FindingInstance.finding_id == target_id
            )
        )
    }
    for row in connection.execute(
        select(
            FindingInstance.asset_id,
            FindingInstance.service_id,
            FindingInstance.instance_status,
        ).where(FindingInstance.finding_id == source_id)
    ):
        if (row.asset_id, row.service_id) not in existing:
            connection.execute(
                insert(FindingInstance).values(
                    org_id=org_id,
                    engagement_id=source.engagement_id,
                    finding_id=target_id,
                    asset_id=row.asset_id,
                    service_id=row.service_id,
                    instance_status=row.instance_status,
                    created_by=actor,
                )
            )
    for link in connection.execute(
        select(
            EvidenceLink.artifact_id,
            EvidenceLink.observation_id,
            EvidenceLink.locator,
            EvidenceLink.relation,
        ).where(EvidenceLink.finding_id == source_id)
    ):
        connection.execute(
            insert(EvidenceLink).values(
                org_id=org_id,
                engagement_id=source.engagement_id,
                finding_id=target_id,
                artifact_id=link.artifact_id,
                observation_id=link.observation_id,
                locator=link.locator,
                relation=link.relation,
                note=f"merged from finding {source_id}"[:1000],
                created_by=actor,
            )
        )
    connection.execute(
        update(Finding)
        .where(Finding.id == source_id)
        .values(
            status="duplicate", duplicate_of=target_id, revision=expected_revision + 1
        )
    )
    # The target changed: new revision, and a confirmed target goes back for review.
    touch_finding(connection, target_id)
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.merged",
        object_type="finding",
        object_id=source_id,
        object_revision=expected_revision + 1,
        reason=f"into {target_id}: {reason.strip()}"[:500],
    )


class ScoreRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


MIN_RATIONALE = 10


def set_cvss(
    connection: Connection,
    *,
    org_id: OrganizationId,
    finding_id: UUID,
    vector: str | None,
    rationale: str,
    expected_revision: int,
    actor: UserId,
) -> None:
    """Store a server-computed CVSS 3.1 base score with its rationale, or clear it.

    Bad vectors are refused. Every change needs a written reason (at least
    MIN_RATIONALE characters); a score keeps it, and so does the revision snapshot.
    """
    rationale = rationale.strip()
    if len(rationale) < MIN_RATIONALE:
        raise ScoreRejected("rationale_required")
    score = base_score(vector) if vector else None
    if vector and score is None:
        raise ScoreRejected("unscorable_vector")
    current = connection.execute(
        select(Finding.revision, Finding.status).where(Finding.id == finding_id)
    ).one_or_none()
    if current is None:
        raise ScoreRejected("finding_unavailable")
    if current.revision != expected_revision:
        raise ScoreRejected("stale_revision")
    if current.status in ("duplicate", "rejected"):
        raise ScoreRejected("finding_closed")
    connection.execute(
        update(Finding)
        .where(Finding.id == finding_id)
        .values(
            cvss_version=score.version if score else None,
            cvss_vector=score.vector if score else None,
            cvss_score=score.score if score else None,
            cvss_severity=score.severity if score else None,
            # Kept when clearing too: it says why the score was removed.
            cvss_rationale=rationale,
            cvss_calculator=CALCULATOR if score else None,
            revision=expected_revision + 1,
        )
    )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.scored",
        object_type="finding",
        object_id=finding_id,
        object_revision=expected_revision + 1,
        # The rationale is analyst text that may name targets; it stays on the finding
        # and its revision history, not in the audit trail.
        reason=f"{score.vector} = {score.score} ({CALCULATOR})"
        if score
        else "score cleared",
    )


class ReviewRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


REVIEW_DECISIONS = {
    "confirm": "confirmed",
    "reject": "rejected",
    "needs_evidence": "needs_evidence",
}


def review_finding(
    connection: Connection,
    *,
    org_id: OrganizationId,
    finding_id: UUID,
    decision: Literal["confirm", "reject", "needs_evidence"],
    reason: str,
    expected_revision: int,
    actor: UserId,
) -> None:
    """Record a reviewer decision. The database enforces who, why and on what evidence."""
    if len(reason.strip()) < 10:
        raise ReviewRejected("reason_required")
    # Locked, so a concurrent edit or evidence change is waited for and then seen as a
    # stale revision instead of failing the update with a serialization error.
    current = connection.execute(
        select(Finding.revision, Finding.status, Finding.created_by)
        .where(Finding.id == finding_id)
        .with_for_update()
    ).one_or_none()
    if current is None:
        raise ReviewRejected("finding_unavailable")
    if current.revision != expected_revision:
        raise ReviewRejected("stale_revision")
    if current.status in ("confirmed", "rejected", "duplicate"):
        raise ReviewRejected("already_decided")
    if current.created_by == actor:
        raise ReviewRejected("author_cannot_review")
    status = REVIEW_DECISIONS[decision]
    try:
        with connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == finding_id)
                .values(
                    status=status,
                    reviewed_by=actor,
                    review_reason=reason.strip(),
                    revision=expected_revision + 1,
                )
            )
    except IntegrityError as error:
        if "independent manual validation" in str(error.orig):
            raise ReviewRejected("manual_validation_required") from None
        # Missing supporting evidence, version-only advisories or a non-reviewer.
        raise ReviewRejected("confirmation_requirements_unmet") from None
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action=f"finding.{status}",
        object_type="finding",
        object_id=finding_id,
        object_revision=expected_revision + 1,
        reason=reason.strip()[:500],
    )


def edit_finding(
    connection: Connection,
    *,
    org_id: OrganizationId,
    finding_id: UUID,
    changes: dict[str, object],
    expected_revision: int,
    reason: str,
    actor: UserId,
) -> None:
    """Change finding content. The prior revision stays in finding_revisions unchanged."""
    allowed = {"title", "category", "summary", "cwe"}
    if not changes or set(changes) - allowed:
        raise ReviewRejected("invalid_changes")
    current = connection.execute(
        select(Finding.revision, Finding.status)
        .where(Finding.id == finding_id)
        .with_for_update()
    ).one_or_none()
    if current is None:
        raise ReviewRejected("finding_unavailable")
    if current.revision != expected_revision:
        raise ReviewRejected("stale_revision")
    if current.status in ("rejected", "duplicate"):
        raise ReviewRejected("already_decided")
    connection.execute(
        update(Finding)
        .where(Finding.id == finding_id)
        .values(**changes, revision=expected_revision + 1)
    )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.edited",
        object_type="finding",
        object_id=finding_id,
        object_revision=expected_revision + 1,
        reason=f"{', '.join(sorted(changes))}: {reason.strip()}"[:500],
    )


def finding_revisions(
    connection: Connection, finding_id: UUID
) -> list[dict[str, object]]:
    rows = connection.execute(
        select(
            FindingRevision.revision,
            FindingRevision.status,
            FindingRevision.snapshot,
            FindingRevision.changed_by,
            FindingRevision.changed_at,
        )
        .where(FindingRevision.finding_id == finding_id)
        .order_by(FindingRevision.revision)
    ).mappings()
    return [dict(row) for row in rows]


def touch_finding(connection: Connection, finding_id: UUID) -> None:
    """Record that a finding's instances or evidence changed.

    Bumps the revision (so a snapshot is taken) and sends a confirmed finding back
    to candidate: what the reviewer confirmed is no longer what the finding says.
    """
    current = connection.execute(
        select(Finding.revision, Finding.status)
        .where(Finding.id == finding_id)
        .with_for_update()
    ).one()
    values: dict[str, object] = {"revision": current.revision + 1}
    if current.status == "confirmed":
        values.update(status="candidate", reviewed_by=None, review_reason=None)
    connection.execute(update(Finding).where(Finding.id == finding_id).values(**values))


def add_finding_evidence(
    connection: Connection,
    *,
    org_id: OrganizationId,
    finding_id: UUID,
    evidence: EvidenceInput,
    expected_revision: int,
    actor: UserId,
) -> None:
    """Add evidence (for example after "needs evidence"). History keeps the prior state."""
    current = connection.execute(
        select(Finding.revision, Finding.status, Finding.engagement_id).where(
            Finding.id == finding_id
        )
    ).one_or_none()
    if current is None:
        raise ReviewRejected("finding_unavailable")
    if current.revision != expected_revision:
        raise ReviewRejected("stale_revision")
    if current.status in ("rejected", "duplicate"):
        raise ReviewRejected("already_decided")
    connection.execute(
        insert(EvidenceLink).values(
            org_id=org_id,
            engagement_id=current.engagement_id,
            finding_id=finding_id,
            artifact_id=evidence.artifact_id,
            observation_id=evidence.observation_id,
            locator=evidence.locator,
            relation=evidence.relation,
            note=evidence.note,
            created_by=actor,
        )
    )
    touch_finding(connection, finding_id)
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.evidence_added",
        object_type="finding",
        object_id=finding_id,
        object_revision=expected_revision + 1,
        reason=evidence.relation,
    )


VALIDATION_METHODS = (
    "manual_reproduction",
    "configuration_review",
    "authenticated_check",
    "vendor_confirmation",
    "client_confirmation",
)


def add_validation(
    connection: Connection,
    *,
    org_id: OrganizationId,
    finding_id: UUID,
    evidence_link_id: UUID,
    method: str,
    limitations: str,
    actor: UserId,
) -> UUID:
    """Record an independent manual check (P-07). The database requires the cited
    evidence to support this finding and to be analyst-collected (no observation)."""
    if method not in VALIDATION_METHODS:
        raise ReviewRejected("invalid_method")
    if len(limitations.strip()) < 10:
        raise ReviewRejected("limitations_required")
    finding = connection.execute(
        select(Finding.engagement_id, Finding.status).where(Finding.id == finding_id)
    ).one_or_none()
    if finding is None:
        raise ReviewRejected("finding_unavailable")
    if finding.status in ("rejected", "duplicate"):
        raise ReviewRejected("already_decided")
    # Independent (P-07 review): a supporting note or file received after the
    # finding was drafted, so never a source the model already cited; not revoked.
    link = connection.execute(
        select(
            EvidenceLink.relation,
            EvidenceLink.observation_id,
            Artifact.state,
            (Artifact.received_at > Finding.created_at).label("after_draft"),
        )
        .join(Artifact, Artifact.id == EvidenceLink.artifact_id)
        .join(Finding, Finding.id == EvidenceLink.finding_id)
        .where(
            EvidenceLink.id == evidence_link_id,
            EvidenceLink.finding_id == finding_id,
        )
    ).one_or_none()
    if (
        link is None
        or link.relation != "supports"
        or link.observation_id is not None
        or not link.after_draft
    ):
        raise ReviewRejected("independent_evidence_required")
    if link.state == "revoked":
        raise ReviewRejected("evidence_revoked")
    # Not a copy (same bytes) of a file the engagement held when it was drafted.
    earlier = aliased(Artifact)
    cited = aliased(Artifact)
    copied = connection.execute(
        select(earlier.id)
        .select_from(EvidenceLink)
        .join(cited, cited.id == EvidenceLink.artifact_id)
        .join(Finding, Finding.id == EvidenceLink.finding_id)
        .join(
            earlier,
            (earlier.engagement_id == Finding.engagement_id)
            & (earlier.sha256 == cited.sha256)
            & (earlier.received_at <= Finding.created_at),
        )
        .where(EvidenceLink.id == evidence_link_id)
        .limit(1)
    ).first()
    if copied is not None:
        raise ReviewRejected("independent_evidence_required")
    validation_id = connection.execute(
        insert(FindingValidation)
        .values(
            org_id=org_id,
            engagement_id=finding.engagement_id,
            finding_id=finding_id,
            evidence_link_id=evidence_link_id,
            method=method,
            limitations=limitations.strip(),
            created_by=actor,
        )
        .returning(FindingValidation.id)
    ).scalar_one()
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.validated",
        object_type="finding",
        object_id=finding_id,
        reason=method,
    )
    return UUID(str(validation_id))


def validations(connection: Connection, finding_id: UUID) -> list[dict[str, object]]:
    return [
        dict(row)
        for row in connection.execute(
            select(
                FindingValidation.id,
                FindingValidation.evidence_link_id,
                FindingValidation.method,
                FindingValidation.limitations,
                FindingValidation.created_by,
                FindingValidation.created_at,
            )
            .where(FindingValidation.finding_id == finding_id)
            .order_by(FindingValidation.created_at, FindingValidation.id)
        ).mappings()
    ]


def set_business_context(
    connection: Connection,
    *,
    org_id: OrganizationId,
    finding_id: UUID,
    criticality: str,
    exposure: str,
    rationale: str,
    actor: UserId,
) -> None:
    """Record business context (P-08). It never touches the CVSS fields."""
    if len(rationale.strip()) < 10:
        raise ReviewRejected("reason_required")
    finding = connection.execute(
        select(Finding.engagement_id).where(Finding.id == finding_id)
    ).one_or_none()
    if finding is None:
        raise ReviewRejected("finding_unavailable")
    connection.execute(
        insert(FindingBusinessContext).values(
            org_id=org_id,
            engagement_id=finding.engagement_id,
            finding_id=finding_id,
            criticality=criticality,
            exposure=exposure,
            rationale=rationale.strip(),
            created_by=actor,
        )
    )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="finding.business_context_set",
        object_type="finding",
        object_id=finding_id,
        reason=f"criticality {criticality}; exposure {exposure}",
    )


def business_context(
    connection: Connection, finding_id: UUID, rating: str | None
) -> dict[str, object]:
    """The current context and the priority it gives; unknown when none recorded."""
    row = connection.execute(
        select(
            FindingBusinessContext.criticality,
            FindingBusinessContext.exposure,
            FindingBusinessContext.rationale,
            FindingBusinessContext.created_by,
            FindingBusinessContext.created_at,
        )
        .where(FindingBusinessContext.finding_id == finding_id)
        .order_by(
            FindingBusinessContext.created_at.desc(), FindingBusinessContext.id.desc()
        )
        .limit(1)
    ).one_or_none()
    criticality = row.criticality if row else "unknown"
    exposure = row.exposure if row else "unknown"
    return {
        "criticality": criticality,
        "exposure": exposure,
        "rationale": row.rationale if row else None,
        "set_by": str(row.created_by) if row else None,
        "set_at": row.created_at.isoformat() if row else None,
        "priority": priority(rating, criticality, exposure),
        "rule": RULE_VERSION,
    }
