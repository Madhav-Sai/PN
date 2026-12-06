"""Reusable finding templates for an organization.

A lead saves the wording of a finding (title, category, summary, CWE) once and
starts later drafts from it. Templates carry no evidence, assets, status or
client identifiers: the API refuses secrets and IP addresses, because a template
is reused across clients. Applying one only fills the draft form; the draft is
reviewed like any other. Rows are never edited: a lead deletes and saves again.
"""

import sqlalchemy as sa
from alembic import op

revision = "0079_finding_templates"
down_revision = "0078_locator_invoker"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
LEAD = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'lead'
    )
"""


def upgrade() -> None:
    op.create_table(
        "finding_templates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("summary", sa.String(4000), nullable=False),
        sa.Column("cwe", sa.String(16)),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("btrim(title) <> ''", name="ck_finding_template_title"),
        sa.CheckConstraint("btrim(summary) <> ''", name="ck_finding_template_summary"),
        sa.CheckConstraint(
            "category ~ '^[a-z_]{3,40}$'", name="ck_finding_template_category"
        ),
        sa.CheckConstraint(
            "cwe IS NULL OR cwe ~ '^CWE-[0-9]{1,5}$'", name="ck_finding_template_cwe"
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_finding_templates_org_title",
        "finding_templates",
        ["org_id", "title"],
        schema="sentinel",
    )
    op.execute("ALTER TABLE sentinel.finding_templates ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.finding_templates FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT, DELETE ON sentinel.finding_templates TO sentinel_runtime")
    op.execute(
        "GRANT INSERT (id, org_id, title, category, summary, cwe, created_by) "
        "ON sentinel.finding_templates TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_finding_templates ON sentinel.finding_templates
        FOR SELECT TO sentinel_runtime USING ({LEAD})
    """)
    op.execute(f"""
        CREATE POLICY add_finding_templates ON sentinel.finding_templates
        FOR INSERT TO sentinel_runtime WITH CHECK ({LEAD} AND created_by = {ACTOR})
    """)
    op.execute(f"""
        CREATE POLICY delete_finding_templates ON sentinel.finding_templates
        FOR DELETE TO sentinel_runtime USING ({LEAD})
    """)


def downgrade() -> None:
    op.drop_table("finding_templates", schema="sentinel")
