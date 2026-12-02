"""Durable approvals for tasks.

When policy requires approval, the task records the one-time approval request bound
to its exact input and scope revision (`tasks.approval_id`). Leaving
`awaiting_approval` for `queued` additionally requires that this approval was granted
for the task's type and pinned scope revision and consumed in the same transaction,
so an approval cannot be reused, skipped, or carried across a scope change.
"""

from alembic import op

revision = "0042_task_approvals"
down_revision = "0041_task_policy"
branch_labels = None
depends_on = None

GUARD = """
CREATE OR REPLACE FUNCTION sentinel.guard_task_queue() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.scope_revision IS NULL
       OR NOT sentinel.task_scope_valid(NEW.org_id, NEW.engagement_id, NEW.scope_revision)
       OR NOT EXISTS (
           SELECT 1 FROM sentinel.task_policy_decisions AS decision
           WHERE decision.task_id = NEW.id AND decision.outcome = 'allow'
             AND decision.scope_revision = NEW.scope_revision
             AND decision.task_version = OLD.version
             AND decision.created_at = now()
       )
    THEN
        RAISE EXCEPTION 'queueing needs an allow policy decision in this transaction'
            USING ERRCODE = '23514';
    END IF;
    IF OLD.state = 'awaiting_approval' AND NOT EXISTS (
        SELECT 1 FROM sentinel.approvals AS approval
        JOIN sentinel.scope_revisions AS scope ON scope.id = approval.scope_revision_id
        WHERE approval.id = NEW.approval_id
          AND approval.org_id = NEW.org_id
          AND approval.engagement_id = NEW.engagement_id
          AND approval.action = NEW.task_type
          AND approval.status = 'consumed'
          AND approval.consumed_at = now()
          AND scope.revision = NEW.scope_revision
    ) THEN
        RAISE EXCEPTION 'queueing an approval-gated task needs its approval consumed now'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sentinel.tasks ADD COLUMN approval_id uuid "
        "REFERENCES sentinel.approvals (id)"
    )
    op.execute("GRANT UPDATE (approval_id) ON sentinel.tasks TO sentinel_runtime")
    op.execute(GUARD)


def downgrade() -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).with_name("0041_task_policy.py")
    spec = importlib.util.spec_from_file_location("_sentinel_0041", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    op.execute(
        module.QUEUE_GUARD.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")
    )
    op.execute("ALTER TABLE sentinel.tasks DROP COLUMN approval_id")
