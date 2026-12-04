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


def assess(
    cited: list[tuple[Cited, Newer | None]], taken_at: datetime
) -> dict[str, Any]:
    """Freshness facts for one finding's cited observations."""
    undated, stale, drift = [], [], []
    limit = taken_at - timedelta(days=MAX_AGE_DAYS)
    for item, newer in cited:
        if item.observed_at is None:
            undated.append(item.link_id)
        elif item.observed_at < limit:
            stale.append(item.link_id)
        if newer is None or _signature(newer) == _signature(item):
            continue
        if (
            item.observed_at is not None
            and newer.observed_at is not None
            and newer.observed_at <= item.observed_at
        ):
            continue  # Not newer as stated by the files.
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
