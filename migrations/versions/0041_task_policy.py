"""Policy at the proposal, queue and worker boundaries.

* Every policy evaluation of a task is recorded in `task_policy_decisions` (append-only).
* A task can enter `queued` only if an `allow` decision for this exact task version,
  naming the task's pinned `scope_revision`, was recorded in the same transaction, and that revision is still
  the one in force. Code that skips the policy check cannot queue work.
* A worker acquiring a lease re-checks the pinned revision. If the scope was revoked,
  replaced or has expired since the task was queued, the task is moved to `blocked`
  and no lease is given. A held lease halts the same way (heartbeat, input and result
  calls are refused; only failure can be reported).
"""

from alembic import op

revision = "0041_task_policy"
down_revision = "0040_graph_checkpoints"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
ORG = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

SCOPE_VALID = """
CREATE FUNCTION sentinel.task_scope_valid(p_org uuid, p_engagement uuid, p_revision integer)
RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
    -- Mirrors authorized_scope(): only the newest decided revision counts.
    SELECT coalesce((
        SELECT decided.revision = p_revision AND decided.status = 'approved'
               AND now() >= decided.starts_at AND now() < decided.expires_at
        FROM sentinel.scope_revisions AS decided
        WHERE decided.org_id = p_org AND decided.engagement_id = p_engagement
          AND decided.status <> 'draft'
        ORDER BY decided.approved_at DESC, decided.revision DESC
        LIMIT 1
    ), false)
$body$
"""

QUEUE_GUARD = """
CREATE FUNCTION sentinel.guard_task_queue() RETURNS trigger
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
    RETURN NEW;
END
$body$
"""

WORKER = """
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;
"""

ACQUIRE = f"""
CREATE OR REPLACE FUNCTION sentinel.acquire_lease(p_task uuid, p_ttl_seconds integer)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    task record;
    lease uuid := gen_random_uuid();
BEGIN
    {WORKER}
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
$body$
"""


def _live_functions(extra_halt: str) -> str:
    """0039's lease functions, with an additional halting condition."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).with_name("0039_live_leases.py")
    spec = importlib.util.spec_from_file_location("_sentinel_0039", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    functions: str = module.FUNCTIONS
    marker = "              AND (e.stop_flag OR e.status IN ('stopped', 'closed'))\n        );"
    assert functions.count(marker) == 4
    functions = functions.replace(marker, marker[:-1] + extra_halt + ";")
    # Only the four lease functions; the revoke trigger function already exists.
    return functions[: functions.index("CREATE FUNCTION sentinel.revoke_task_lease()")]


SCOPE_HALT = """
        OR NOT sentinel.task_scope_valid(
            lease.org_id, lease.engagement_id,
            (SELECT t.scope_revision FROM sentinel.tasks AS t WHERE t.id = lease.task_id)
        )"""


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.tasks ADD COLUMN scope_revision integer")
    op.execute(
        "ALTER TABLE sentinel.tasks ADD CONSTRAINT ck_task_scope_revision "
        "CHECK (scope_revision IS NULL OR scope_revision >= 1)"
    )
    op.execute("GRANT UPDATE (scope_revision) ON sentinel.tasks TO sentinel_runtime")
    op.execute("""
        CREATE TABLE sentinel.task_policy_decisions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            task_id uuid NOT NULL,
            task_version integer NOT NULL,
            stage varchar(8) NOT NULL,
            outcome varchar(16) NOT NULL,
            reasons text[] NOT NULL DEFAULT '{}',
            policy_version varchar(32) NOT NULL,
            scope_revision integer,
            decided_by uuid NOT NULL REFERENCES sentinel.users (id),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_task_policy_task FOREIGN KEY (org_id, engagement_id, task_id)
                REFERENCES sentinel.tasks (org_id, engagement_id, id),
            CONSTRAINT ck_task_policy_stage CHECK (stage IN ('proposal', 'queue')),
            CONSTRAINT ck_task_policy_outcome
                CHECK (outcome IN ('allow', 'require_approval', 'deny')),
            CONSTRAINT ck_task_policy_allow CHECK (
                outcome <> 'allow' OR scope_revision IS NOT NULL
            )
        )
    """)
    op.execute(
        "CREATE INDEX ix_sentinel_task_policy_decisions_task "
        "ON sentinel.task_policy_decisions (task_id)"
    )
    op.execute("""
        CREATE TRIGGER task_policy_decisions_append_only BEFORE UPDATE OR DELETE
        ON sentinel.task_policy_decisions
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.task_policy_decisions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.task_policy_decisions FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.task_policy_decisions TO sentinel_runtime")
    op.execute(
        "GRANT INSERT (org_id, engagement_id, task_id, task_version, stage, outcome, "
        "reasons, "
        "policy_version, scope_revision, decided_by) "
        "ON sentinel.task_policy_decisions TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_task_policy_decisions ON sentinel.task_policy_decisions
        FOR SELECT TO sentinel_runtime USING (org_id = {ORG})
    """)
    op.execute(f"""
        CREATE POLICY add_task_policy_decisions ON sentinel.task_policy_decisions
        FOR INSERT TO sentinel_runtime
        WITH CHECK (org_id = {ORG} AND decided_by = {ACTOR})
    """)
    op.execute(SCOPE_VALID)
    op.execute(QUEUE_GUARD)
    op.execute("""
        CREATE TRIGGER task_queue_guard BEFORE UPDATE OF state ON sentinel.tasks
        FOR EACH ROW WHEN (NEW.state = 'queued' AND OLD.state <> 'queued')
        EXECUTE FUNCTION sentinel.guard_task_queue()
    """)
    op.execute(ACQUIRE)
    op.execute(_live_functions(SCOPE_HALT))


def downgrade() -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).with_name("0039_live_leases.py")
    spec = importlib.util.spec_from_file_location("_sentinel_0039", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    functions: str = module.FUNCTIONS
    op.execute(
        functions[: functions.index("CREATE FUNCTION sentinel.revoke_task_lease()")]
    )
    path = Path(__file__).with_name("0037_worker_leases.py")
    spec = importlib.util.spec_from_file_location("_sentinel_0037", path)
    assert spec is not None and spec.loader is not None
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    start = old.FUNCTIONS.index("CREATE FUNCTION sentinel.acquire_lease(")
    end = old.FUNCTIONS.index("$body$;", start) + len("$body$;")
    op.execute(
        old.FUNCTIONS[start:end].replace(
            "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"
        )
    )
    op.execute("DROP TRIGGER task_queue_guard ON sentinel.tasks")
    op.execute("DROP FUNCTION sentinel.guard_task_queue()")
    op.execute("DROP FUNCTION sentinel.task_scope_valid(uuid, uuid, integer)")
    op.execute("DROP TABLE sentinel.task_policy_decisions")
    op.execute("ALTER TABLE sentinel.tasks DROP COLUMN scope_revision")
