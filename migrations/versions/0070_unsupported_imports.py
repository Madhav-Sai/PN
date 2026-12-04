"""Record imports refused as unsupported, leaving the evidence quarantined (P-09)."""

from alembic import op

revision = "0070_unsupported_imports"
down_revision = "0069_independent_validation"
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
    _constraint((*OLD, "unsupported"))


def downgrade() -> None:
    # Attempts are history; an earlier schema calls an unsupported file invalid input.
    op.execute("ALTER TABLE sentinel.import_attempts DISABLE TRIGGER USER")
    op.execute(
        "UPDATE sentinel.import_attempts SET outcome = 'invalid_input' "
        "WHERE outcome = 'unsupported'"
    )
    op.execute("ALTER TABLE sentinel.import_attempts ENABLE TRIGGER USER")
    _constraint(OLD)
