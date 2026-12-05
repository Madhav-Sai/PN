"""Build and store immutable report data snapshots (M6-09).

The snapshot is assembled from the caller's view under row security, in one
REPEATABLE READ transaction (the caller opens it), then written as canonical JSON with
its SHA-256. Only confirmed findings are included; every other finding is counted by
status so the report can say what it leaves out. Nothing here is generated text.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from packages.database.audit import record_event
from packages.database.checks import EFFECTIVE
from packages.database.coverage_report import coverage_report
from packages.database.findings import business_context
from packages.database.freshness import freshness
from packages.database.models import (
    AdvisoryMatch,
    Artifact,
    Asset,
    Engagement,
    EvidenceLink,
    Finding,
    FindingInstance,
    FindingValidation,
    MethodologyCheck,
    Observation,
    ReportSnapshot,
    ScopeRevision,
)
from packages.domain.freshness import MAX_AGE_DAYS
from packages.domain.identity import OrganizationId, ScopeRevisionStatus, UserId
from packages.domain.methodology import LoadedCatalog
from packages.domain.provenance import (
    Provenance,
    evidence_provenance,
    finding_provenance,
)

SCHEMA = "pn.report-snapshot.v1"
SEVERITIES = ("critical", "high", "medium", "low", "none", "unscored")
# Stated in every snapshot: what this product did and did not do.
STANDING_LIMITATIONS = (
    "Findings come from imported evidence and analyst review. PN Sentinel performed "
    "no target-facing testing.",
    "Only findings a reviewer confirmed are reported; other findings are counted, "
    "not described.",
    "Coverage counts only checks of the stated methodology version for assets in "
    "scope when the snapshot was taken.",
)


class SnapshotRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class SnapshotRecord:
    id: UUID
    engagement_id: UUID
    revision: int
    schema_version: str
    scope_revision: int
    content_sha256: str
    created_by: UUID
    created_at: datetime


def canonical(value: Any) -> str:
    """One text for one value: sorted keys, no spaces, UTF-8 kept as is."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _findings(
    connection: Connection, engagement_id: UUID, taken_at: datetime
) -> list[dict[str, Any]]:
    rows = (
        connection.execute(
            select(*Finding.__table__.columns)
            .where(
                Finding.engagement_id == engagement_id, Finding.status == "confirmed"
            )
            .order_by(Finding.created_at, Finding.id)
        )
        .mappings()
        .all()
    )
    findings = []
    for row in rows:
        instances = connection.execute(
            select(
                FindingInstance.id,
                FindingInstance.asset_id,
                FindingInstance.service_id,
                FindingInstance.instance_status,
                Asset.asset_type,
                Asset.canonical_identifier,
            )
            .join(Asset, Asset.id == FindingInstance.asset_id)
            .where(FindingInstance.finding_id == row["id"])
            .order_by(Asset.canonical_identifier, FindingInstance.id)
        ).all()
        evidence = connection.execute(
            select(
                EvidenceLink.id,
                EvidenceLink.artifact_id,
                EvidenceLink.observation_id,
                EvidenceLink.locator,
                EvidenceLink.relation,
                EvidenceLink.note,
                Artifact.sha256,
                Artifact.source,
                Artifact.received_at,
                Observation.parser,
                Observation.observed_at,
            )
            .join(Artifact, Artifact.id == EvidenceLink.artifact_id)
            .outerjoin(Observation, Observation.id == EvidenceLink.observation_id)
            .where(EvidenceLink.finding_id == row["id"])
            .order_by(EvidenceLink.created_at, EvidenceLink.id)
        ).all()
        checked = connection.execute(
            select(
                FindingValidation.method,
                FindingValidation.limitations,
                FindingValidation.created_by,
                FindingValidation.created_at,
                FindingValidation.evidence_link_id,
            )
            .where(FindingValidation.finding_id == row["id"])
            .order_by(FindingValidation.created_at, FindingValidation.id)
        ).all()
        vendor = connection.execute(
            select(
                AdvisoryMatch.advisory_id,
                AdvisoryMatch.advisory_version,
                AdvisoryMatch.basis,
            )
            .where(AdvisoryMatch.finding_id == row["id"])
            .distinct()
            .order_by(AdvisoryMatch.advisory_id, AdvisoryMatch.advisory_version)
        ).all()
        findings.append(
            {
                "id": str(row["id"]),
                "revision": row["revision"],
                "title": row["title"],
                "category": row["category"],
                "summary": row["summary"],
                "cwe": row["cwe"],
                "origin": row["origin"],
                "provenance": finding_provenance(row["origin"]).value,
                "uncertainty": row["uncertainty"],
                "severity": {
                    "cvss_version": row["cvss_version"],
                    "vector": row["cvss_vector"],
                    "score": str(row["cvss_score"])
                    if row["cvss_score"] is not None
                    else None,
                    "rating": row["cvss_severity"] or "unscored",
                    "rationale": row["cvss_rationale"],
                    "calculator": row["cvss_calculator"],
                },
                "review": {
                    "reviewed_by": str(row["reviewed_by"]),
                    # P-11 review: the client reads a name; the ID stays for tracing.
                    "reviewer_name": connection.scalar(
                        select(func.sentinel.finding_reviewer_name(row["id"]))
                    ),
                    "reason": row["review_reason"],
                    "reviewed_at": _iso(row["reviewed_at"]),
                },
                "affected": [
                    {
                        "instance_id": str(i.id),
                        "asset_id": str(i.asset_id),
                        "asset_type": i.asset_type,
                        "asset": i.canonical_identifier,
                        "service_id": str(i.service_id) if i.service_id else None,
                        "status": i.instance_status,
                    }
                    for i in instances
                ],
                "evidence": [
                    {
                        "link_id": str(e.id),
                        "artifact_id": str(e.artifact_id),
                        "artifact_sha256": e.sha256,
                        "observation_id": str(e.observation_id)
                        if e.observation_id
                        else None,
                        "locator": e.locator,
                        "relation": e.relation,
                        "note": e.note,
                        # P-02: the source, and the original times, never import time.
                        "provenance": evidence_provenance(
                            e.source, e.observation_id
                        ).value,
                        "parser": e.parser,
                        "observed_at": _iso(e.observed_at),
                        "received_at": _iso(e.received_at),
                    }
                    for e in evidence
                ],
                # P-05: undated, stale and drifted evidence, as of taken_at.
                "freshness": freshness(
                    connection,
                    ((e.id, e.observation_id) for e in evidence),
                    taken_at,
                ),
                # P-08: business priority, separate from the CVSS block above.
                "business": business_context(
                    connection, row["id"], row["cvss_severity"] or "unscored"
                ),
                # P-07: independent manual checks and their limits.
                "validations": [
                    {
                        "method": v.method,
                        "limitations": v.limitations,
                        "validated_by": str(v.created_by),
                        "validated_at": _iso(v.created_at),
                        "evidence_link_id": str(v.evidence_link_id),
                    }
                    for v in checked
                ],
                "vendor_references": [
                    {
                        "advisory_id": v.advisory_id,
                        "advisory_version": v.advisory_version,
                        "basis": v.basis,
                        "provenance": Provenance.VENDOR.value,
                    }
                    for v in vendor
                ],
            }
        )
    return findings


def build_content(
    connection: Connection, engagement_id: UUID, catalog: LoadedCatalog
) -> dict[str, Any]:
    """The snapshot's data, as the caller can see it now. Refuses without a scope."""
    engagement = connection.execute(
        select(Engagement.id, Engagement.name, Engagement.assessment_type).where(
            Engagement.id == engagement_id
        )
    ).one_or_none()
    if engagement is None:
        raise SnapshotRefused("engagement_unavailable")
    scope = connection.execute(
        select(
            ScopeRevision.revision,
            ScopeRevision.rules,
            ScopeRevision.rules_hash,
            ScopeRevision.approved_at,
        )
        .where(
            ScopeRevision.engagement_id == engagement_id,
            ScopeRevision.approved_at.is_not(None),
        )
        .order_by(ScopeRevision.revision.desc())
        .limit(1)
    ).one_or_none()
    if scope is None:
        raise SnapshotRefused("scope_never_approved")
    taken_at: datetime = connection.execute(select(func.now())).scalar_one()
    findings = _findings(connection, engagement_id, taken_at)
    excluded = Counter(
        dict(
            connection.execute(
                select(Finding.status, func.count())
                .where(
                    Finding.engagement_id == engagement_id,
                    Finding.status != "confirmed",
                )
                .group_by(Finding.status)
            ).all()
        )
    )
    distribution = Counter(f["severity"]["rating"] for f in findings)
    coverage = coverage_report(connection, engagement_id, catalog)
    rules = scope.rules
    return {
        "schema": SCHEMA,
        "taken_at": _iso(taken_at),
        # P-05: the rule the freshness facts below were computed with.
        "freshness_policy": {"max_age_days": MAX_AGE_DAYS},
        "engagement": {
            "id": str(engagement.id),
            "name": engagement.name,
            "assessment_type": engagement.assessment_type,
        },
        "scope": {
            "revision": scope.revision,
            "rules_hash": scope.rules_hash,
            "approved_at": _iso(scope.approved_at),
            "authorization_reference": rules.get("authorization_reference"),
            # P-01: the signed authorization record, frozen with the report.
            "client_authorizer": rules.get("client_authorizer"),
            "authorization_signed_at": rules.get("authorization_signed_at"),
            "authorization_document_sha256": rules.get("authorization_document_sha256"),
            "ai_processing": rules.get("ai_processing"),
            "starts_at": rules.get("starts_at"),
            "expires_at": rules.get("expires_at"),
            "targets": rules.get("targets", []),
            "exclusions": rules.get("exclusions", []),
            "allowed_activities": rules.get("allowed_activities", []),
            "classification": rules.get("classification"),
        },
        "methodology": {
            "catalog": catalog.catalog.name,
            "version": catalog.catalog.version,
            "sha256": catalog.sha256,
        },
        "coverage": coverage,
        "limitations": {
            "standing": list(STANDING_LIMITATIONS),
            "open_checks": coverage["limits"],
            "open_checks_truncated": coverage["limits_truncated"],
            "excluded_checks": coverage["excluded"],
            # P-11: what the report cannot speak for.
            **asset_gaps(connection, engagement_id),
        },
        "findings": findings,
        "severity_distribution": {s: distribution.get(s, 0) for s in SEVERITIES},
        "findings_not_reported": {
            status: excluded.get(status, 0)
            for status in ("candidate", "needs_evidence", "rejected", "duplicate")
        },
    }


def create_snapshot(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    engagement_id: UUID,
    catalog: LoadedCatalog,
) -> SnapshotRecord:
    content = build_content(connection, engagement_id, catalog)
    text = canonical(content)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    revision = (
        connection.scalar(
            select(func.coalesce(func.max(ReportSnapshot.revision), 0)).where(
                ReportSnapshot.engagement_id == engagement_id
            )
        )
        or 0
    ) + 1
    snapshot_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                insert(ReportSnapshot).values(
                    id=snapshot_id,
                    org_id=org_id,
                    engagement_id=engagement_id,
                    revision=revision,
                    schema_version=SCHEMA,
                    scope_revision=content["scope"]["revision"],
                    content=text,
                    content_sha256=digest,
                    created_by=actor,
                )
            )
    except IntegrityError:
        raise SnapshotRefused("concurrent_snapshot") from None
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="report.snapshot_created",
        object_type="report_snapshot",
        object_id=snapshot_id,
        object_revision=revision,
        reason=f"revision {revision}, {len(content['findings'])} findings, {digest}",
    )
    return get_snapshot_record(connection, snapshot_id)


FIELDS = (
    ReportSnapshot.id,
    ReportSnapshot.engagement_id,
    ReportSnapshot.revision,
    ReportSnapshot.schema_version,
    ReportSnapshot.scope_revision,
    ReportSnapshot.content_sha256,
    ReportSnapshot.created_by,
    ReportSnapshot.created_at,
)


def get_snapshot_record(connection: Connection, snapshot_id: UUID) -> SnapshotRecord:
    row = connection.execute(
        select(*FIELDS).where(ReportSnapshot.id == snapshot_id)
    ).one_or_none()
    if row is None:
        raise SnapshotRefused("snapshot_unavailable")
    return SnapshotRecord(*row)


def list_snapshots(connection: Connection, engagement_id: UUID) -> list[SnapshotRecord]:
    rows = connection.execute(
        select(*FIELDS)
        .where(ReportSnapshot.engagement_id == engagement_id)
        .order_by(ReportSnapshot.revision.desc())
        .limit(200)
    ).all()
    return [SnapshotRecord(*row) for row in rows]


def snapshot_content(connection: Connection, snapshot_id: UUID) -> tuple[str, str]:
    """The stored text and hash, re-verified on read."""
    row = connection.execute(
        select(ReportSnapshot.content, ReportSnapshot.content_sha256).where(
            ReportSnapshot.id == snapshot_id
        )
    ).one_or_none()
    if row is None:
        raise SnapshotRefused("snapshot_unavailable")
    if hashlib.sha256(row.content.encode("utf-8")).hexdigest() != row.content_sha256:
        raise SnapshotRefused("snapshot_integrity_failure")
    return row.content, row.content_sha256


def scope_revoked(connection: Connection, snapshot_id: UUID) -> bool:
    """Whether the scope revision a snapshot rests on is no longer approved (P-01).

    Fails closed: a status the caller cannot establish counts as withdrawn.
    """
    status = connection.execute(
        text("SELECT sentinel.snapshot_scope_status(:snapshot)"),
        {"snapshot": snapshot_id},
    ).scalar_one_or_none()
    return status != ScopeRevisionStatus.APPROVED


ASSET_GAP_LIMIT = 200
OPEN_STATES = ("open", "open|filtered")


def asset_gaps(connection: Connection, engagement_id: UUID) -> dict[str, Any]:
    """In-scope assets the report cannot speak for (P-11).

    inaccessible: no visible observation of an open port (down, filtered, or its
    only evidence revoked); unassessed: no check on it passed or failed."""
    in_scope = (
        select(Asset.id, Asset.canonical_identifier)
        .where(Asset.engagement_id == engagement_id, EFFECTIVE == "in_scope")
        .subquery()
    )
    reachable = (
        select(Observation.asset_id)
        .where(
            Observation.engagement_id == engagement_id,
            Observation.state.in_(OPEN_STATES),
        )
        .distinct()
    )
    assessed = (
        select(MethodologyCheck.asset_id)
        .where(
            MethodologyCheck.engagement_id == engagement_id,
            MethodologyCheck.status.in_(("pass", "fail")),
            MethodologyCheck.asset_id.is_not(None),
        )
        .distinct()
    )

    def listed(excluding: Any) -> tuple[list[str], bool]:
        rows = (
            connection.execute(
                select(in_scope.c.canonical_identifier)
                .where(in_scope.c.id.not_in(excluding))
                .order_by(in_scope.c.canonical_identifier)
                .limit(ASSET_GAP_LIMIT + 1)
            )
            .scalars()
            .all()
        )
        return list(rows[:ASSET_GAP_LIMIT]), len(rows) > ASSET_GAP_LIMIT

    inaccessible, inaccessible_more = listed(reachable)
    unassessed, unassessed_more = listed(assessed)
    return {
        "inaccessible_assets": inaccessible,
        "inaccessible_assets_truncated": inaccessible_more,
        "unassessed_assets": unassessed,
        "unassessed_assets_truncated": unassessed_more,
    }
