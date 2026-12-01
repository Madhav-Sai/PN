"""Append-only log of every import attempt and its outcome."""

import sqlalchemy as sa
from alembic import op

revision = "0019_import_attempts"
down_revision = "0018_review_fixes"
branch_labels = None
depends_on = None

VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = import_attempts.org_id
          AND engagement.id = import_attempts.engagement_id
    )
"""
OUTCOMES = (
    "completed",
    "incomplete",
    "invalid_input",
    "contract_violation",
    "timeout",
    "failed",
    "unavailable",
    "retry_limit",
)


def upgrade() -> None:
    op.create_table(
        "import_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("adapter", sa.String(64), nullable=False),
        sa.Column("parser_version", sa.String(32)),
        sa.Column("outcome", sa.String(18), nullable=False),
        sa.Column("detail", sa.String(500)),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.CheckConstraint(
            "outcome IN (" + ", ".join(f"'{o}'" for o in OUTCOMES) + ")",
            name="ck_import_attempt_outcome",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_import_attempts_artifact",
        "import_attempts",
        ["org_id", "artifact_id", "created_at"],
        schema="sentinel",
    )
    op.execute("""
        CREATE TRIGGER import_attempts_append_only
        BEFORE UPDATE OR DELETE ON sentinel.import_attempts
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.import_attempts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.import_attempts FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.import_attempts TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, artifact_id, adapter, parser_version,
                      outcome, detail, created_by)
        ON sentinel.import_attempts TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_import_attempts ON sentinel.import_attempts
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY add_import_attempts ON sentinel.import_attempts
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {VISIBLE}
            AND created_by = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
        )
    """)


def downgrade() -> None:
    op.drop_table("import_attempts", schema="sentinel")
