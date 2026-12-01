"""CVSS v3.1 base vector and computed score on findings; all set or all empty."""

import sqlalchemy as sa
from alembic import op

revision = "0025_finding_cvss"
down_revision = "0024_finding_duplicates"
branch_labels = None
depends_on = None

COLUMNS = ("cvss_version", "cvss_vector", "cvss_score", "cvss_severity")


def upgrade() -> None:
    op.add_column(
        "findings", sa.Column("cvss_version", sa.String(4)), schema="sentinel"
    )
    op.add_column(
        "findings", sa.Column("cvss_vector", sa.String(64)), schema="sentinel"
    )
    op.add_column(
        "findings", sa.Column("cvss_score", sa.Numeric(3, 1)), schema="sentinel"
    )
    op.add_column(
        "findings", sa.Column("cvss_severity", sa.String(8)), schema="sentinel"
    )
    op.create_check_constraint(
        "ck_finding_cvss",
        "findings",
        "(cvss_vector IS NULL AND cvss_score IS NULL AND cvss_version IS NULL "
        "AND cvss_severity IS NULL) OR (cvss_version IS NOT NULL AND cvss_vector IS NOT NULL "
        # NULL comparisons would otherwise make the constraint pass silently.
        "AND cvss_score IS NOT NULL AND cvss_severity IS NOT NULL AND cvss_version = '3.1' "
        "AND cvss_vector LIKE 'CVSS:3.1/%' AND cvss_score BETWEEN 0 AND 10 "
        "AND cvss_severity IN ('none', 'low', 'medium', 'high', 'critical'))",
        schema="sentinel",
    )
    op.execute(
        f"GRANT UPDATE ({', '.join(COLUMNS)}) ON sentinel.findings TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute(
        f"REVOKE UPDATE ({', '.join(COLUMNS)}) ON sentinel.findings FROM sentinel_runtime"
    )
    op.drop_constraint("ck_finding_cvss", "findings", schema="sentinel", type_="check")
    for column in reversed(COLUMNS):
        op.drop_column("findings", column, schema="sentinel")
