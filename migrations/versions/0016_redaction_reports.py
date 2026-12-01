"""Keep the redaction report (kinds, lines, counts; never values) with each derivative."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0016_redaction_reports"
down_revision = "0015_artifact_derivatives"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "artifact_derivatives", sa.Column("details", JSONB()), schema="sentinel"
    )
    op.create_check_constraint(
        "ck_derivative_redaction_details",
        "artifact_derivatives",
        "reason <> 'redaction' OR (details ? 'ambiguous' AND details ? 'hits')",
        schema="sentinel",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_derivative_redaction_details",
        "artifact_derivatives",
        schema="sentinel",
        type_="check",
    )
    op.drop_column("artifact_derivatives", "details", schema="sentinel")
