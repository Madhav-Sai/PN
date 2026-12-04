"""Collect the facts for evidence freshness and drift (P-05)."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Connection

from packages.database.models import Observation
from packages.domain.freshness import Cited, Newer, assess

# Bounded: the most recently recorded observations of one service.
MAX_COMPARED = 200


def _label(service: object, key: str) -> str | None:
    value = service.get(key) if isinstance(service, dict) else None
    return str(value) if value is not None else None


def freshness(
    connection: Connection,
    links: Iterable[tuple[object, object | None]],
    taken_at: datetime,
) -> dict[str, Any]:
    """`links`: (evidence link ID, cited observation ID or None) for one finding.

    Only observations the caller can see count, so revoked evidence (0065) is
    neither cited nor treated as newer."""
    cited = [(str(link), obs) for link, obs in links if obs is not None]
    if not cited:
        return assess([], taken_at)
    rows = {
        row.id: row
        for row in connection.execute(
            select(
                Observation.id,
                Observation.service_id,
                Observation.observed_at,
                Observation.state,
                Observation.service,
            ).where(Observation.id.in_([UUID(str(obs)) for _, obs in cited]))
        )
    }
    facts: list[tuple[Cited, Newer | list[Newer] | None]] = []
    for link, obs in cited:
        row = rows.get(UUID(str(obs)))
        if row is None:
            continue  # Hidden (revoked): release QA blocks it separately.
        item = Cited(
            link,
            row.observed_at,
            row.state,
            _label(row.service, "product"),
            _label(row.service, "version"),
        )
        others: list[Newer] = []
        if row.service_id is not None:
            others = [
                Newer(
                    str(other.id),
                    other.observed_at,
                    other.created_at,
                    other.state,
                    _label(other.service, "product"),
                    _label(other.service, "version"),
                )
                for other in connection.execute(
                    select(
                        Observation.id,
                        Observation.observed_at,
                        Observation.created_at,
                        Observation.state,
                        Observation.service,
                    )
                    .where(
                        Observation.service_id == row.service_id,
                        Observation.id != row.id,
                    )
                    .order_by(Observation.created_at.desc(), Observation.id)
                    .limit(MAX_COMPARED)
                )
            ]
        facts.append((item, others))
    return assess(facts, taken_at)
