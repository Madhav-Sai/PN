"""Why a finding was scored as it was, and which calculator computed it (M6-06).

The design requires severity to record its calculation version and rationale, and to
stay unscored rather than guess. A vector is now set only with a written rationale
(enforced by the API and `set_cvss`); the calculator version names the scoring code.

Findings scored before this migration have a vector and no rationale, so the check
only forbids a calculator without a vector and rationale. A rationale with no vector
records why a score was cleared. Each revision snapshot
(`to_jsonb(NEW)`) carries both columns, so the history shows why a score changed.
"""

import sqlalchemy as sa
from alembic import op

revision = "0054_cvss_rationale"
down_revision = "0053_reviewer_approval_context"
branch_labels = None
depends_on = None

COLUMNS = ("cvss_rationale", "cvss_calculator")


def upgrade() -> None:
    op.add_column(
        "findings", sa.Column("cvss_rationale", sa.String(2000)), schema="sentinel"
    )
    op.add_column(
        "findings", sa.Column("cvss_calculator", sa.String(32)), schema="sentinel"
    )
    op.create_check_constraint(
        "ck_finding_cvss_rationale",
        "findings",
        # A calculator only with a vector and its rationale; a rationale alone says
        # why a score was cleared.
        "(cvss_calculator IS NULL OR (cvss_vector IS NOT NULL "
        "AND cvss_rationale IS NOT NULL)) "
        "AND (cvss_rationale IS NULL OR length(btrim(cvss_rationale)) >= 10)",
        schema="sentinel",
    )
    op.execute(
        f"GRANT UPDATE ({', '.join(COLUMNS)}) ON sentinel.findings TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute(
        f"REVOKE UPDATE ({', '.join(COLUMNS)}) ON sentinel.findings FROM sentinel_runtime"
    )
    op.drop_constraint(
        "ck_finding_cvss_rationale", "findings", schema="sentinel", type_="check"
    )
    for column in reversed(COLUMNS):
        op.drop_column("findings", column, schema="sentinel")
