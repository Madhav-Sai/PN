"""Record background imports as queued until they finish.

A background import writes a "queued" attempt before it returns, then the parse
writes its real outcome as a later attempt. If the server stops in between, the
queued attempt is the last one and the evidence stays quarantined: the API reports
it as interrupted after a while, and the analyst imports it again.
"""

from alembic import op

revision = "0080_queued_imports"
down_revision = "0079_finding_templates"
branch_labels = None
depends_on = None

OLD = (
    "completed",
    "incomplete",
    "invalid_input",
    "contract_violation",
    "timeout",
    "failed",
    "unavailable",
    "retry_limit",
    "unsupported",
)


def _constraint(outcomes: tuple[str, ...]) -> None:
    op.execute(
        "ALTER TABLE sentinel.import_attempts DROP CONSTRAINT ck_import_attempt_outcome"
    )
    op.execute(
        "ALTER TABLE sentinel.import_attempts ADD CONSTRAINT ck_import_attempt_outcome "
        "CHECK (outcome IN (" + ", ".join(f"'{o}'" for o in outcomes) + "))"
    )


def upgrade() -> None:
    _constraint((*OLD, "queued"))


def downgrade() -> None:
    # Attempts are history; an earlier schema has no queued state.
    op.execute("ALTER TABLE sentinel.import_attempts DISABLE TRIGGER USER")
    op.execute(
        "UPDATE sentinel.import_attempts SET outcome = 'unavailable' "
        "WHERE outcome = 'queued'"
    )
    op.execute("ALTER TABLE sentinel.import_attempts ENABLE TRIGGER USER")
    _constraint(OLD)
