"""Read one run's lifecycle events after a cursor, in commit order.

The cursor is `<txid>.<id>` (see migration 0049). Only events of transactions that
finished before every transaction still in progress are returned, ordered by
`(txid, id)`, so an event can never appear behind a cursor already handed out:
replaying from a cursor neither skips nor repeats an event. Reads run as the caller
inside its tenant transaction: row security limits them to the caller's organization
and visible engagements, and an unknown or invisible run is `run_unavailable`.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import cast, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.types import Text

from packages.database.models import LifecycleEvent, Run
from packages.database.runs import TransitionRejected

MAX_PAGE = 200
CURSOR = re.compile(r"^(0|[1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,18})$")
FINISHED = text("pg_snapshot_xmin(pg_current_snapshot())")


class BadCursor(ValueError):
    pass


@dataclass(frozen=True)
class Cursor:
    txid: int
    id: int

    def __str__(self) -> str:
        return f"{self.txid}.{self.id}"

    @classmethod
    def parse(cls, value: str) -> "Cursor":
        match = CURSOR.fullmatch(value.strip())
        if match is None:
            raise BadCursor("invalid cursor")
        txid, event = int(match[1]), int(match[2])
        if txid >= 2**64 or event >= 2**63:
            raise BadCursor("invalid cursor")
        return cls(txid, event)


START = Cursor(0, 0)


@dataclass(frozen=True)
class RunEvent:
    cursor: Cursor
    object_type: str
    object_id: UUID
    from_state: str | None
    to_state: str
    reason: str | None
    version: int
    at: datetime


def run_events(
    connection: Connection,
    run_id: UUID,
    after: Cursor = START,
    limit: int = MAX_PAGE,
) -> list[RunEvent]:
    if connection.scalar(select(Run.id).where(Run.id == run_id)) is None:
        raise TransitionRejected("run_unavailable")
    txid = cast(LifecycleEvent.txid, Text)
    rows = connection.execute(
        select(
            txid.label("txid"),
            LifecycleEvent.id,
            LifecycleEvent.object_type,
            LifecycleEvent.object_id,
            LifecycleEvent.from_state,
            LifecycleEvent.to_state,
            LifecycleEvent.reason,
            LifecycleEvent.version,
            LifecycleEvent.at,
        )
        .where(
            LifecycleEvent.run_id == run_id,
            text(
                "(sentinel.lifecycle_events.txid, sentinel.lifecycle_events.id) "
                "> (CAST(:after_txid AS xid8), :after_id)"
            ).bindparams(after_txid=str(after.txid), after_id=after.id),
            LifecycleEvent.txid < FINISHED,
        )
        .order_by(LifecycleEvent.txid, LifecycleEvent.id)
        .limit(max(1, min(limit, MAX_PAGE)))
    ).all()
    return [
        RunEvent(
            Cursor(int(row.txid), row.id),
            row.object_type,
            row.object_id,
            row.from_state,
            row.to_state,
            row.reason,
            row.version,
            row.at,
        )
        for row in rows
    ]
