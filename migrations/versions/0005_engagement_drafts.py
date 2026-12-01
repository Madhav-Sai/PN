"""Create tenant-scoped engagement drafts."""

import sqlalchemy as sa
from alembic import op

revision = "0005_engagement_drafts"
down_revision = "0004_tenant_rls"
branch_labels = None
depends_on = None

LEAD = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND lead_id = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = engagements.org_id AND membership.user_id = engagements.lead_id
          AND membership.role = 'lead'
    )
    AND EXISTS (
        SELECT 1 FROM sentinel.organizations AS organization
        WHERE organization.id = engagements.org_id AND organization.status = 'active'
    )
"""


def upgrade() -> None:
    op.create_table(
        "engagements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            nullable=False,
        ),
        sa.Column(
            "lead_id", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("assessment_type", sa.String(7), nullable=False),
        sa.Column("status", sa.String(7), nullable=False, server_default="draft"),
        sa.Column("stop_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "org_id", "lead_id", "idempotency_key", name="uq_engagement_create_key"
        ),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_engagement_name_present"),
        sa.CheckConstraint(
            "assessment_type IN ('network')", name="ck_engagement_assessment_type"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'stopped', 'closed')",
            name="ck_engagement_status",
        ),
        sa.CheckConstraint("version >= 1", name="ck_engagement_positive_version"),
        schema="sentinel",
    )
    op.execute("ALTER TABLE sentinel.engagements ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.engagements FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.engagements TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, lead_id, name, assessment_type, idempotency_key, request_digest)
        ON sentinel.engagements TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_own_engagement ON sentinel.engagements FOR SELECT TO sentinel_runtime
        USING ({LEAD})
    """)
    op.execute(f"""
        CREATE POLICY create_own_draft ON sentinel.engagements FOR INSERT TO sentinel_runtime
        WITH CHECK (status = 'draft' AND NOT stop_flag AND version = 1 AND {LEAD})
    """)


def downgrade() -> None:
    op.drop_table("engagements", schema="sentinel")
