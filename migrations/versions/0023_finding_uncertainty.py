"""Uncertainty on findings; reviewers may read findings and normalized evidence, not raw artifacts."""

import sqlalchemy as sa
from alembic import op

revision = "0023_finding_uncertainty"
down_revision = "0022_advisory_matches"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
REVIEWER = f"""
    EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""
# Reviewers need the normalized evidence a finding cites; raw artifacts stay lead-only.
TABLES = (
    "findings",
    "finding_instances",
    "evidence_links",
    "advisory_matches",
    "observations",
    "services",
    "assets",
)


def upgrade() -> None:
    op.add_column(
        "findings",
        sa.Column(
            "uncertainty", sa.String(7), nullable=False, server_default="unknown"
        ),
        schema="sentinel",
    )
    op.create_check_constraint(
        "ck_finding_uncertainty",
        "findings",
        "uncertainty IN ('low', 'medium', 'high', 'unknown')",
        schema="sentinel",
    )
    op.execute(
        "GRANT INSERT (uncertainty), UPDATE (uncertainty) ON sentinel.findings TO sentinel_runtime"
    )
    # Reviewers decide findings org-wide (ADR-014), so they may read them; raw artifacts stay
    # visible only through the engagement as before.
    for table in TABLES:
        op.execute(f"""
            CREATE POLICY review_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING (org_id = {TENANT} AND {REVIEWER})
        """)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY review_{table} ON sentinel.{table}")
    op.execute(
        "REVOKE INSERT (uncertainty), UPDATE (uncertainty) ON sentinel.findings FROM sentinel_runtime"
    )
    op.drop_constraint(
        "ck_finding_uncertainty", "findings", schema="sentinel", type_="check"
    )
    op.drop_column("findings", "uncertainty", schema="sentinel")
