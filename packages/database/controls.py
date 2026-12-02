"""The platform-wide stop switch. Only the operator's database login can change it.

Usage (operator, with an administrative DATABASE_URL or DATABASE_URL_FILE):
    python -m packages.database.controls status
    python -m packages.database.controls stop --operator NAME --reason TEXT
    python -m packages.database.controls resume --operator NAME --reason TEXT
"""

import argparse
import sys

from sqlalchemy import create_engine, select, text, update
from sqlalchemy.engine import Connection

from packages.database.connection import database_url
from packages.database.models import GlobalControl

GLOBAL_LOCK = "sentinel.global-stop"
# Same statement as sentinel.redispatch_queued (migration 0050), for every tenant.
REDISPATCH_ALL = """
    UPDATE sentinel.job_outbox AS o
    SET dispatched_at = NULL
    FROM sentinel.tasks AS t
    WHERE o.task_id = t.id AND o.task_version = t.version
      AND t.state = 'queued' AND o.dispatched_at IS NOT NULL
"""


def hold_global_stop_shared(connection: Connection) -> None:
    connection.execute(
        text("SELECT pg_advisory_xact_lock_shared(hashtextextended(:k, 0))"),
        {"k": GLOBAL_LOCK},
    )


def global_stop_active(connection: Connection) -> bool:
    """Fail closed: a missing or unreadable control row counts as stopped."""
    stopped = connection.execute(
        select(GlobalControl.stopped).where(GlobalControl.id == 1)
    ).scalar_one_or_none()
    return stopped is not False


def set_global_stop(
    connection: Connection, *, stopped: bool, operator: str, reason: str
) -> None:
    if not operator.strip() or not reason.strip():
        raise ValueError("operator and reason are required")
    # Waits for in-flight authorized writes, which hold this lock shared.
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": GLOBAL_LOCK},
    )
    connection.execute(
        update(GlobalControl)
        .where(GlobalControl.id == 1)
        .values(stopped=stopped, changed_by=operator.strip(), reason=reason.strip())
    )
    if not stopped:
        # Intents dispatched during the stop were refused a lease; dispatch them again.
        connection.execute(text(REDISPATCH_ALL))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m packages.database.controls")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    for name in ("stop", "resume"):
        command = commands.add_parser(name)
        command.add_argument("--operator", required=True)
        command.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as connection:
            if args.command != "status":
                set_global_stop(
                    connection,
                    stopped=args.command == "stop",
                    operator=args.operator,
                    reason=args.reason,
                )
            stopped = global_stop_active(connection)
    finally:
        engine.dispose()
    print("global stop: " + ("ACTIVE" if stopped else "inactive"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
