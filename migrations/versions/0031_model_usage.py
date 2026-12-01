"""Per-call model usage records: local or remote, with cost labelled estimate or actual."""

import sqlalchemy as sa
from alembic import op

revision = "0031_model_usage"
down_revision = "0030_third_review_fixes"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "model_usage",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            nullable=False,
        ),
        sa.Column("engagement_id", sa.Uuid()),
        sa.Column("task", sa.String(32), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("local", sa.Boolean(), nullable=False),
        sa.Column("mode", sa.String(9), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("cost_inr", sa.Numeric(12, 4), nullable=False, server_default="0"),
        sa.Column("cost_basis", sa.String(8), nullable=False),
        sa.Column(
            "reservation_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.budget_reservations.id"),
        ),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("mode IN ('model', 'rule_only')", name="ck_usage_mode"),
        sa.CheckConstraint(
            "cost_basis IN ('none', 'estimate', 'actual')", name="ck_usage_cost_basis"
        ),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND latency_ms >= 0 AND cost_inr >= 0",
            name="ck_usage_non_negative",
        ),
        # Local or rule-only work costs nothing; remote work must label its cost and
        # be covered by a budget reservation.
        sa.CheckConstraint(
            "(local AND cost_inr = 0 AND cost_basis = 'none' AND reservation_id IS NULL) "
            "OR (NOT local AND cost_basis IN ('estimate', 'actual') AND reservation_id IS NOT NULL)",
            name="ck_usage_locality_cost",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_model_usage_period",
        "model_usage",
        ["org_id", "created_at"],
        schema="sentinel",
    )
    op.execute("""
        CREATE TRIGGER model_usage_append_only BEFORE UPDATE OR DELETE ON sentinel.model_usage
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.model_usage ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.model_usage FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.model_usage TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, task, prompt_version, provider, model, local, mode,
                      outcome, input_tokens, output_tokens, latency_ms, cost_inr, cost_basis,
                      reservation_id, created_by)
        ON sentinel.model_usage TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_model_usage ON sentinel.model_usage FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT})
    """)
    op.execute(f"""
        CREATE POLICY add_model_usage ON sentinel.model_usage FOR INSERT TO sentinel_runtime
        WITH CHECK (org_id = {TENANT} AND created_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("model_usage", schema="sentinel")
