"""Read helpers over normalized inventory. Every query runs under tenant RLS."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.engine import Connection

from packages.database.models import Asset, Observation


@dataclass(frozen=True)
class ServiceLabel:
    """One distinct way a service was described, and every observation that said so."""

    name: str | None
    product: str | None
    version: str | None
    observation_ids: tuple[UUID, ...]


def service_labels(connection: Connection, service_id: UUID) -> list[ServiceLabel]:
    """All labels ever reported for a service. Conflicts are kept, never resolved silently."""
    rows = connection.execute(
        select(Observation.id, Observation.service)
        .where(Observation.service_id == service_id)
        .order_by(Observation.observed_at.nulls_last(), Observation.id)
    ).all()
    grouped: dict[tuple[str | None, str | None, str | None], list[UUID]] = {}
    for row in rows:
        service = row.service or {}
        key = tuple(
            value if isinstance(value, str) else None
            for value in (
                service.get("name"),
                service.get("product"),
                service.get("version"),
            )
        )
        grouped.setdefault(key, []).append(row.id)  # type: ignore[arg-type]
    return [
        ServiceLabel(name, product, version, tuple(ids))
        for (name, product, version), ids in grouped.items()
    ]


def reclassify_assets(connection: Connection, engagement_id: UUID) -> int:
    """Recompute every asset's scope status from the current approved scope.

    The database trigger decides the outcome; this only asks it to run.
    """
    return connection.execute(
        update(Asset)
        .where(Asset.engagement_id == engagement_id)
        .values(scope_status=Asset.scope_status)
    ).rowcount


def acknowledge_quarantine(connection: Connection, asset_id: UUID) -> bool:
    """Record that an analyst reviewed a quarantined asset. It stays out of scope."""
    return (
        connection.execute(
            update(Asset)
            .where(
                Asset.id == asset_id,
                Asset.scope_status != "in_scope",
                Asset.scope_review == "pending",
            )
            .values(scope_review="acknowledged")
        ).rowcount
        == 1
    )


def effective_scope_status(
    status: str,
    valid_from: datetime | None,
    valid_until: datetime | None,
    now: datetime,
) -> str:
    """Scope as of `now`: outside the governing window every asset is unscoped.

    Mirrors sentinel.effective_scope_status; the stored status is relative to the
    governing revision, not the clock.
    """
    if status == "unscoped" or valid_from is None or valid_until is None:
        return "unscoped"
    if now < valid_from or now >= valid_until:
        return "unscoped"
    return status
