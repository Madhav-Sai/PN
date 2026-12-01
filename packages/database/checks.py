"""Engagement methodology checks: deterministic planning and rule-bound status changes."""

from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection

from packages.database.audit import record_event
from packages.database.models import Asset, MethodologyCheck, Observation, Service
from packages.domain.identity import EngagementId, OrganizationId, UserId
from packages.domain.methodology import AssetFacts, LoadedCatalog, ServiceFacts, plan


class CheckStatus(StrEnum):
    PENDING = "pending"
    PASS = "pass"
    FAIL = "fail"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"


NEEDS_RATIONALE = frozenset({CheckStatus.NOT_APPLICABLE, CheckStatus.BLOCKED})
MIN_RATIONALE = 10


class CheckRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


EFFECTIVE = func.sentinel.effective_scope_status(
    Asset.scope_status, Asset.scope_valid_from, Asset.scope_valid_until
)


def in_scope_facts(
    connection: Connection, engagement_id: EngagementId
) -> tuple[list[AssetFacts], dict[str, UUID], dict[tuple[str, str, int], UUID]]:
    """Facts for assets in scope now, from each service's current observation."""
    assets = {
        row.canonical_identifier: row.id
        for row in connection.execute(
            select(Asset.id, Asset.canonical_identifier).where(
                Asset.engagement_id == engagement_id, EFFECTIVE == "in_scope"
            )
        )
    }
    services: dict[tuple[str, str, int], UUID] = {}
    facts: dict[str, list[ServiceFacts]] = {address: [] for address in assets}
    rows = connection.execute(
        select(
            Asset.canonical_identifier,
            Service.id,
            Service.protocol,
            Service.port,
            Observation.state,
            Observation.service,
            Observation.attributes,
        )
        .join(Service, Service.asset_id == Asset.id)
        .join(Observation, Observation.id == Service.current_observation_id)
        .where(Asset.engagement_id == engagement_id, EFFECTIVE == "in_scope")
    )
    for row in rows:
        service = row.service or {}
        attributes = row.attributes or {}
        services[(row.canonical_identifier, row.protocol, row.port)] = row.id
        facts[row.canonical_identifier].append(
            ServiceFacts(
                protocol=row.protocol,
                port=row.port,
                state=row.state,
                name=service.get("name"),
                tunnel=service.get("tunnel"),
                has_version=bool(
                    service.get("version") or attributes.get("version_label")
                ),
            )
        )
    return (
        [AssetFacts(address, tuple(items)) for address, items in sorted(facts.items())],
        assets,
        services,
    )


def sync_checks(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    loaded: LoadedCatalog,
    actor: UserId,
) -> int:
    """Create any missing applicable checks. Existing checks and their status are kept."""
    facts, assets, services = in_scope_facts(connection, engagement_id)
    created = 0
    for planned in plan(loaded.catalog, facts):
        check = loaded.catalog.check(planned.check_id)
        asset_id = assets.get(planned.asset) if planned.asset else None
        service_id = (
            services.get((planned.asset, planned.protocol, planned.port))
            if planned.asset and planned.protocol and planned.port is not None
            else None
        )
        created += len(
            connection.execute(
                insert(MethodologyCheck)
                .values(
                    org_id=org_id,
                    engagement_id=engagement_id,
                    catalog_name=loaded.catalog.name,
                    catalog_version=loaded.catalog.version,
                    catalog_sha256=loaded.sha256,
                    check_id=check.id,
                    check_version=check.version,
                    asset_id=asset_id,
                    service_id=service_id,
                )
                .on_conflict_do_nothing(constraint="uq_methodology_check_target")
                .returning(MethodologyCheck.id)
            ).all()
        )
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="checks.synced",
        object_type="engagement",
        object_id=engagement_id,
        reason=f"{loaded.catalog.name} {loaded.catalog.version}: {created} new checks",
    )
    return created


def decide_check(
    connection: Connection,
    *,
    org_id: OrganizationId,
    check_id: UUID,
    status: CheckStatus,
    rationale: str | None,
    expected_version: int,
    actor: UserId,
) -> dict[str, Any]:
    text = rationale.strip() if rationale else None
    if status in NEEDS_RATIONALE and (text is None or len(text) < MIN_RATIONALE):
        raise CheckRejected("rationale_required")
    current = connection.execute(
        select(MethodologyCheck.version).where(MethodologyCheck.id == check_id)
    ).scalar_one_or_none()
    if current is None:
        raise CheckRejected("check_unavailable")
    if current != expected_version:
        raise CheckRejected("stale_version")
    row = (
        connection.execute(
            update(MethodologyCheck)
            .where(
                MethodologyCheck.id == check_id,
                MethodologyCheck.version == expected_version,
            )
            .values(
                status=status,
                rationale=text,
                decided_by=None if status is CheckStatus.PENDING else actor,
                version=expected_version + 1,
            )
            .returning(*MethodologyCheck.__table__.columns)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise CheckRejected("stale_version")
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="check.status_changed",
        object_type="methodology_check",
        object_id=check_id,
        object_revision=row["version"],
        reason=f"{row['check_id']}: {status.value}",
    )
    return dict(row)
