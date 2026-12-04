"""Refuse to lease a queued task whose approval has since expired (H-05).

An approval-gated task consumes its one-time approval when it is queued. If the
approval's validity window ends while the task is still waiting, the decision is
stale: `acquire_lease` now parks the task as `blocked`
(`approval_expired_after_queue`), as it already does when the scope changes after
queueing, and requeueing sends it back through the policy check, which asks for a
new approval. No other behaviour of `acquire_lease` changes.
"""

from alembic import op

revision = "0062_approval_expiry"
down_revision = "0061_outbox_reconcile"
branch_labels = None
depends_on = None

PREVIOUS = r"""
CREATE OR REPLACE FUNCTION sentinel.acquire_lease(p_task uuid, p_ttl_seconds integer)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog'
AS $function$
DECLARE
    worker uuid;
    task record;
    lease uuid := gen_random_uuid();
BEGIN
    
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;

    IF p_ttl_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid_lease_ttl' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('sentinel.global-stop', 0));
    IF EXISTS (SELECT 1 FROM sentinel.global_controls WHERE stopped) THEN
        RAISE EXCEPTION 'global_stop' USING ERRCODE = '55000';
    END IF;
    SELECT t.id, t.org_id, t.engagement_id, t.state, t.version, t.scope_revision INTO task
    FROM sentinel.tasks AS t WHERE t.id = p_task FOR UPDATE;
    IF NOT FOUND OR task.state <> 'queued' THEN
        RAISE EXCEPTION 'task_not_queued' USING ERRCODE = '55000';
    END IF;
    IF EXISTS (
        SELECT 1 FROM sentinel.engagements AS e
        WHERE e.org_id = task.org_id AND e.id = task.engagement_id
          AND (e.stop_flag OR e.status IN ('stopped', 'closed'))
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'engagement_stopped' USING ERRCODE = '55000';
    END IF;
    IF NOT sentinel.task_scope_valid(task.org_id, task.engagement_id, task.scope_revision)
    THEN
        -- The authorization changed after queueing: park the task for a new check.
        UPDATE sentinel.tasks
        SET state = 'blocked', state_reason = 'scope_changed_after_queue',
            version = task.version + 1
        WHERE id = task.id;
        RETURN NULL;
    END IF;
    UPDATE sentinel.tasks
    SET state = 'running', state_reason = 'leased', version = task.version + 1
    WHERE id = task.id;
    INSERT INTO sentinel.task_leases
        (id, task_id, org_id, engagement_id, worker_id, task_version, expires_at)
    VALUES
        (lease, task.id, task.org_id, task.engagement_id, worker, task.version + 1,
         now() + make_interval(secs => p_ttl_seconds));
    UPDATE sentinel.workers SET last_seen_at = now() WHERE id = worker;
    RETURN lease;
END
$function$
"""

CURRENT = r"""
CREATE OR REPLACE FUNCTION sentinel.acquire_lease(p_task uuid, p_ttl_seconds integer)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog'
AS $function$
DECLARE
    worker uuid;
    task record;
    lease uuid := gen_random_uuid();
BEGIN
    
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;

    IF p_ttl_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid_lease_ttl' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('sentinel.global-stop', 0));
    IF EXISTS (SELECT 1 FROM sentinel.global_controls WHERE stopped) THEN
        RAISE EXCEPTION 'global_stop' USING ERRCODE = '55000';
    END IF;
    SELECT t.id, t.org_id, t.engagement_id, t.state, t.version, t.scope_revision INTO task
    FROM sentinel.tasks AS t WHERE t.id = p_task FOR UPDATE;
    IF NOT FOUND OR task.state <> 'queued' THEN
        RAISE EXCEPTION 'task_not_queued' USING ERRCODE = '55000';
    END IF;
    IF EXISTS (
        SELECT 1 FROM sentinel.engagements AS e
        WHERE e.org_id = task.org_id AND e.id = task.engagement_id
          AND (e.stop_flag OR e.status IN ('stopped', 'closed'))
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'engagement_stopped' USING ERRCODE = '55000';
    END IF;
    IF NOT sentinel.task_scope_valid(task.org_id, task.engagement_id, task.scope_revision)
    THEN
        -- The authorization changed after queueing: park the task for a new check.
        UPDATE sentinel.tasks
        SET state = 'blocked', state_reason = 'scope_changed_after_queue',
            version = task.version + 1
        WHERE id = task.id;
        RETURN NULL;
    END IF;
    -- H-05: an approval-gated task whose approval expired while it waited in the
    -- queue is stale; park it, so requeueing asks for a fresh approval.
    IF EXISTS (
        SELECT 1 FROM sentinel.tasks AS t
        JOIN sentinel.approvals AS a ON a.id = t.approval_id
        WHERE t.id = task.id AND a.expires_at <= now()
    ) THEN
        UPDATE sentinel.tasks
        SET state = 'blocked', state_reason = 'approval_expired_after_queue',
            version = task.version + 1
        WHERE id = task.id;
        RETURN NULL;
    END IF;
    UPDATE sentinel.tasks
    SET state = 'running', state_reason = 'leased', version = task.version + 1
    WHERE id = task.id;
    INSERT INTO sentinel.task_leases
        (id, task_id, org_id, engagement_id, worker_id, task_version, expires_at)
    VALUES
        (lease, task.id, task.org_id, task.engagement_id, worker, task.version + 1,
         now() + make_interval(secs => p_ttl_seconds));
    UPDATE sentinel.workers SET last_seen_at = now() WHERE id = worker;
    RETURN lease;
END
$function$
"""


def upgrade() -> None:
    op.execute(CURRENT)


def downgrade() -> None:
    op.execute(PREVIOUS)
