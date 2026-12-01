"""Link derived artifacts (parser output, redactions) to their immutable originals."""

import sqlalchemy as sa
from alembic import op

revision = "0015_artifact_derivatives"
down_revision = "0014_asset_scope"
branch_labels = None
depends_on = None

VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = artifact_derivatives.org_id
          AND engagement.id = artifact_derivatives.engagement_id
    )
"""


def upgrade() -> None:
    op.create_table(
        "artifact_derivatives",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("original_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("derived_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("tool_version", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("original_sha256", sa.String(64), nullable=False),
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
            ["org_id", "engagement_id", "original_artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "derived_artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.UniqueConstraint("derived_artifact_id", name="uq_derivative_once"),
        sa.CheckConstraint(
            "original_artifact_id <> derived_artifact_id", name="ck_derivative_distinct"
        ),
        sa.CheckConstraint(
            "reason IN ('normalized_output', 'redaction')", name="ck_derivative_reason"
        ),
        sa.CheckConstraint(
            "original_sha256 ~ '^[0-9a-f]{64}$'", name="ck_derivative_original_sha256"
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_artifact_derivatives_original",
        "artifact_derivatives",
        ["org_id", "original_artifact_id"],
        schema="sentinel",
    )
    op.execute("""
        CREATE TRIGGER artifact_derivatives_append_only
        BEFORE UPDATE OR DELETE ON sentinel.artifact_derivatives
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.artifact_derivatives ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.artifact_derivatives FORCE ROW LEVEL SECURITY")
    op.execute(
        "GRANT SELECT, INSERT ON sentinel.artifact_derivatives TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_artifact_derivatives ON sentinel.artifact_derivatives
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    # A derivative must name the original's current hash and be created by the caller.
    op.execute(f"""
        CREATE POLICY add_artifact_derivatives ON sentinel.artifact_derivatives
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {VISIBLE}
            AND created_by = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
            AND EXISTS (
                SELECT 1 FROM sentinel.artifacts AS original
                WHERE original.id = artifact_derivatives.original_artifact_id
                  AND original.sha256 = artifact_derivatives.original_sha256
                  AND original.source <> 'derived'
            )
            AND EXISTS (
                SELECT 1 FROM sentinel.artifacts AS derived
                WHERE derived.id = artifact_derivatives.derived_artifact_id
                  AND derived.source = 'derived'
            )
        )
    """)


def downgrade() -> None:
    op.drop_table("artifact_derivatives", schema="sentinel")
