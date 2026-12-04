"""Evidence freshness and drift (P-05).

Deterministic rules over facts the snapshot already holds:

* undated: a cited observation states no time, so its freshness is unknown;
* stale: it was observed more than `MAX_AGE_DAYS` before the snapshot;
* drift: a newer observation of the same service disagrees with the cited one
  (state, product or version). Drift recorded after the finding's review blocks
  release until a reviewer looks again; stale and undated evidence are warnings.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

MAX_AGE_DAYS = 90


@dataclass(frozen=True)
class Cited:
    link_id: str
    observed_at: datetime | None
    state: str | None
    product: str | None
    version: str | None


@dataclass(frozen=True)
class Newer:
    observation_id: str
    observed_at: datetime | None
    recorded_at: datetime
    state: str | None
    product: str | None
    version: str | None


def _signature(item: Cited | Newer) -> tuple[str | None, str | None, str | None]:
    return (item.state, item.product, item.version)


def _drifts(item: Cited, other: Newer) -> bool:
    if _signature(other) == _signature(item):
        return False
    # Newer as the files state it; an undated side cannot be ordered, so it counts.
    return (
        item.observed_at is None
        or other.observed_at is None
        or other.observed_at > item.observed_at
    )


def assess(
    cited: list[tuple[Cited, Newer | list[Newer] | None]], taken_at: datetime
) -> dict[str, Any]:
    """Freshness facts for one finding's cited observations.

    Every other observation of the service is considered, not only the one that
    claims the latest time, so a file stating a far-future time with the old values
    cannot mask a genuine change (P-05 review)."""
    undated, stale, drift = [], [], []
    limit = taken_at - timedelta(days=MAX_AGE_DAYS)
    for item, others in cited:
        if item.observed_at is None:
            undated.append(item.link_id)
        elif item.observed_at < limit:
            stale.append(item.link_id)
        candidates = [others] if isinstance(others, Newer) else list(others or [])
        changed = [other for other in candidates if _drifts(item, other)]
        if not changed:
            continue
        newer = max(changed, key=lambda other: other.recorded_at)
        drift.append(
            {
                "link_id": item.link_id,
                "newer_observation_id": newer.observation_id,
                "newer_observed_at": newer.observed_at.isoformat()
                if newer.observed_at
                else None,
                "recorded_at": newer.recorded_at.isoformat(),
                "was": list(_signature(item)),
                "now": list(_signature(newer)),
            }
        )
    return {"undated": undated, "stale": stale, "drift": drift}
