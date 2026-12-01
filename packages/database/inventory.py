"""Read helpers over normalized inventory. Every query runs under tenant RLS."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Connection

from packages.database.models import Observation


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
