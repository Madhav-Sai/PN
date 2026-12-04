"""Business context for findings, separate from CVSS (P-08).

An analyst records how critical the affected system is and how exposed it is,
with a reason. Rows are append-only; the newest one is current, so earlier
context stays visible in history. Nothing here changes the CVSS score.
"""

import sqlalchemy as sa
from alembic import op

revision = "0068_business_context"
down_revision = "0067_finding_validations"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
TABLE = "finding_business_contexts"
VISIBLE = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = {TABLE}.org_id
          AND engagement.id = {TABLE}.engagement_id
    )
"""
REVIEWER = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("criticality", sa.String(8), nullable=False),
        sa.Column("exposure", sa.String(8), nullable=False),
        sa.Column("rationale", sa.String(2000), nullable=False),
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
            ["org_id", "engagement_id", "finding_id"],
            [
                "sentinel.findings.org_id",
                "sentinel.findings.engagement_id",
                "sentinel.findings.id",
            ],
        ),
        sa.CheckConstraint(
            "criticality IN ('low', 'medium', 'high', 'critical', 'unknown')",
            name="ck_business_criticality",
        ),
        sa.CheckConstraint(
            "exposure IN ('isolated', 'internal', 'internet', 'unknown')",
            name="ck_business_exposure",
        ),
        sa.CheckConstraint(
            "length(btrim(rationale)) >= 10", name="ck_business_rationale"
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_business_contexts_finding",
        TABLE,
        ["finding_id"],
        schema="sentinel",
    )
    op.execute(f"""
        CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON sentinel.{TABLE}
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute(f"ALTER TABLE sentinel.{TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE sentinel.{TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"GRANT SELECT ON sentinel.{TABLE} TO sentinel_runtime")
    op.execute(
        "GRANT INSERT (id, org_id, engagement_id, finding_id, criticality, exposure, "
        f"rationale, created_by) ON sentinel.{TABLE} TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_{TABLE} ON sentinel.{TABLE}
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY review_{TABLE} ON sentinel.{TABLE}
        FOR SELECT TO sentinel_runtime USING ({REVIEWER})
    """)
    op.execute(f"""
        CREATE POLICY add_{TABLE} ON sentinel.{TABLE}
        FOR INSERT TO sentinel_runtime WITH CHECK ({VISIBLE} AND created_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table(TABLE, schema="sentinel")
