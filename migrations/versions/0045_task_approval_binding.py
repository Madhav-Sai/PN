"""Bind each task approval to its task in the database (review 3, finding A1).

* `approvals.task_id` names the task an approval was requested for. It is part of the
  approval's immutable binding and is shown with the request, so a decider approves
  that task.
* The runtime can no longer set `tasks.approval_id`. Only
  `sentinel.await_task_approval(...)` sets it, as part of the transition
  policy_check -> awaiting_approval, and only with a pending approval requested by the
  caller for this very task, its engagement and its action.
* Queueing an approval-gated task also requires that the consumed approval names the
  task, so one task's approval can never queue another.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "0045_task_approval_binding"
down_revision = "0044_worker_evidence"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
ORG = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"


def _earlier(name: str) -> ModuleType:
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_sentinel_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _approval_guard(with_task: bool) -> str:
    guard: str = _earlier("0008_approvals").GUARD
    guard = guard.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")
    if with_task:
        for side in ("NEW", "OLD"):
            old = f"{side}.expires_at, {side}.idempotency_key)"
            assert guard.count(old) == 1
            guard = guard.replace(
                old, f"{side}.expires_at, {side}.idempotency_key, {side}.task_id)"
            )
    return guard


def _queue_guard(with_task: bool) -> str:
    guard: str = _earlier("0042_task_approvals").GUARD
    if with_task:
        old = "        WHERE approval.id = NEW.approval_id\n"
        assert guard.count(old) == 1
        guard = guard.replace(
            old,
            old
            + "          AND approval.task_id = NEW.id\n"
            + "          AND NEW.approval_id IS NOT DISTINCT FROM OLD.approval_id\n",
        )
    return guard


BIND = f"""
CREATE FUNCTION sentinel.await_task_approval(
    p_task uuid, p_approval uuid, p_version integer, p_scope_revision integer,
    p_reason text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    actor uuid := {ACTOR};
    org uuid := {ORG};
    task record;
BEGIN
    IF actor IS NULL OR org IS NULL OR NOT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        WHERE m.org_id = org AND m.user_id = actor
    ) THEN
        RAISE EXCEPTION 'tenant_context_required' USING ERRCODE = '42501';
    END IF;
    SELECT t.id, t.engagement_id, t.task_type, t.state, t.version INTO task
    FROM sentinel.tasks AS t WHERE t.id = p_task AND t.org_id = org FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'task_unavailable' USING ERRCODE = '42501';
    END IF;
    IF task.state <> 'policy_check' OR task.version <> p_version THEN
        RAISE EXCEPTION 'task_not_in_policy_check' USING ERRCODE = '55000';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM sentinel.approvals AS a
        WHERE a.id = p_approval AND a.org_id = org AND a.task_id = task.id
          AND a.engagement_id = task.engagement_id AND a.action = task.task_type::text
          AND a.status = 'pending' AND a.requested_by = actor
    ) THEN
        RAISE EXCEPTION 'approval_not_for_task' USING ERRCODE = '23514';
    END IF;
    UPDATE sentinel.tasks
    SET state = 'awaiting_approval', state_reason = left(p_reason, 500),
        version = p_version + 1, scope_revision = p_scope_revision,
        approval_id = p_approval
    WHERE id = task.id;
END
$body$
"""
SIGNATURE = "sentinel.await_task_approval(uuid, uuid, integer, integer, text)"


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.approvals ADD COLUMN task_id uuid")
    op.execute(
        "ALTER TABLE sentinel.approvals ADD CONSTRAINT fk_approval_task "
        "FOREIGN KEY (org_id, engagement_id, task_id) "
        "REFERENCES sentinel.tasks (org_id, engagement_id, id)"
    )
    op.execute("GRANT INSERT (task_id) ON sentinel.approvals TO sentinel_runtime")
    op.execute(_approval_guard(with_task=True))
    op.execute("REVOKE UPDATE (approval_id) ON sentinel.tasks FROM sentinel_runtime")
    op.execute(BIND)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO sentinel_runtime")
    op.execute(_queue_guard(with_task=True))


def downgrade() -> None:
    op.execute(_queue_guard(with_task=False))
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    op.execute("GRANT UPDATE (approval_id) ON sentinel.tasks TO sentinel_runtime")
    op.execute(_approval_guard(with_task=False))
    op.execute("REVOKE INSERT (task_id) ON sentinel.approvals FROM sentinel_runtime")
    op.execute("ALTER TABLE sentinel.approvals DROP CONSTRAINT fk_approval_task")
    op.execute("ALTER TABLE sentinel.approvals DROP COLUMN task_id")
