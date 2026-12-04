"""Execute approved engagement deletions (M7-09). Operator only:

    python -m packages.database.retention status
    python -m packages.database.retention purge [--min-age-hours 24]

Connects with DATABASE_URL_FILE, the operator's owner login: only it may run
`sentinel.purge_engagement`. Each approved request older than the cooling-off period
is purged in its own transaction (every engagement row, then a tombstone and an
audit event); then the evidence files it listed are removed from ARTIFACT_ROOT and
marked deleted. A file step that fails is retried on the next run, so a crash
between the database commit and the file removal leaves a recorded to-do, never a
silent orphan. Do not run during a backup (docs/operations/backup-restore.md).
"""

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from packages.database.connection import database_url
from packages.database.models import DeletionRequest, PurgedObject
from packages.storage.objects import ObjectStore, artifact_store_from_environment


@dataclass(frozen=True)
class PurgeOutcome:
    request_id: UUID
    purged: bool
    detail: str


def due_requests(connection: Connection) -> list[UUID]:
    return list(
        connection.execute(
            select(DeletionRequest.id)
            .where(
                DeletionRequest.decision == "approved",
                DeletionRequest.executed_at.is_(None),
            )
            .order_by(DeletionRequest.decided_at)
        ).scalars()
    )


def purge_one(engine: Engine, request_id: UUID, min_age: timedelta) -> PurgeOutcome:
    try:
        with engine.begin() as connection:
            tombstone = connection.execute(
                text("SELECT sentinel.purge_engagement(:request, :age)"),
                {"request": request_id, "age": min_age},
            ).scalar_one()
    except DBAPIError as error:
        # The function's refusals are fixed codes (cooling off, legal hold...).
        reason = str(getattr(error, "orig", error)).split("\n")[0].strip()[:200]
        return PurgeOutcome(request_id, False, reason)
    return PurgeOutcome(request_id, True, json.dumps(tombstone, sort_keys=True))


def remove_files(engine: Engine, store: ObjectStore) -> int:
    """Delete every listed object not yet removed; idempotent."""
    with engine.connect() as connection:
        pending = connection.execute(
            select(PurgedObject.request_id, PurgedObject.object_key).where(
                PurgedObject.deleted_at.is_(None)
            )
        ).all()
    removed = 0
    for request_id, key in pending:
        store.delete(key)  # Missing files are fine: the goal is that none remain.
        with engine.begin() as connection:
            connection.execute(
                text("SELECT sentinel.mark_object_purged(:request, :key)"),
                {"request": request_id, "key": key},
            )
        removed += 1
    return removed


def purge_all(
    engine: Engine, store: ObjectStore, min_age: timedelta
) -> tuple[list[PurgeOutcome], int]:
    with engine.connect() as connection:
        due = due_requests(connection)
    outcomes = [purge_one(engine, request_id, min_age) for request_id in due]
    return outcomes, remove_files(engine, store)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m packages.database.retention")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    purge = commands.add_parser("purge")
    purge.add_argument("--min-age-hours", type=float, default=24.0)
    args = parser.parse_args(argv)
    engine = create_engine(database_url())
    try:
        if args.command == "status":
            with engine.connect() as connection:
                due = due_requests(connection)
                files = connection.execute(
                    select(PurgedObject.object_key).where(
                        PurgedObject.deleted_at.is_(None)
                    )
                ).all()
            print(f"approved requests awaiting purge: {len(due)}")
            print(f"evidence files awaiting removal: {len(files)}")
            return 0
        if args.min_age_hours < 1:
            print("FAIL: keep at least one hour of cooling-off", file=sys.stderr)
            return 2
        outcomes, removed = purge_all(
            engine,
            artifact_store_from_environment(),
            timedelta(hours=args.min_age_hours),
        )
    finally:
        engine.dispose()
    for outcome in outcomes:
        state = "purged" if outcome.purged else "not purged"
        print(f"{outcome.request_id}: {state}: {outcome.detail}")
    print(f"evidence files removed: {removed}")
    return 0 if all(o.purged for o in outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
