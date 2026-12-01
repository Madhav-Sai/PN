"""Create the PN Sentinel schema."""

from alembic import op
from sqlalchemy.schema import CreateSchema, DropSchema

revision = "0001_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(CreateSchema("sentinel"))


def downgrade() -> None:
    op.execute(DropSchema("sentinel"))
