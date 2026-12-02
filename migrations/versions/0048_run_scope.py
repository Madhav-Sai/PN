"""Bind a run to the scope revision it started under.

The coordinator records the revision in force when it moves a run from `created` to
`running`. A paused run resumes only while that same revision is still in force (see
packages/database/run_control.py).
"""

from alembic import op

revision = "0048_run_scope"
down_revision = "0047_run_halt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.runs ADD COLUMN scope_revision integer")
    op.execute(
        "ALTER TABLE sentinel.runs ADD CONSTRAINT ck_run_scope_revision "
        "CHECK (scope_revision IS NULL OR scope_revision >= 1)"
    )
    op.execute("GRANT UPDATE (scope_revision) ON sentinel.runs TO sentinel_runtime")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (scope_revision) ON sentinel.runs FROM sentinel_runtime")
    op.execute("ALTER TABLE sentinel.runs DROP CONSTRAINT ck_run_scope_revision")
    op.execute("ALTER TABLE sentinel.runs DROP COLUMN scope_revision")
