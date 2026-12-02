"""Review 4 fixes.

* Queued tasks whose intent was dispatched while their run, engagement or the whole
  platform was halted are re-dispatched on resume: `sentinel.redispatch_queued` (lead
  of the organization, via the API role) and the operator's global resume reset
  `dispatched_at` on the current intent of each still-queued task. Only the table
  owner (definer functions) or a superuser may reset it; everyone else may still only
  mark an intent dispatched once.
* `runs.scope_revision` is write-once.
* `guard_run_open` holds the run row FOR SHARE while inserting a task, so an insert
  racing `halt_run` either commits before the halt's task sweep or sees the run halted.
* `model_usage.run_id` references the run within the same organization and engagement.
"""

from alembic import op

revision = "0050_review4_fixes"
down_revision = "0049_run_events"
branch_labels = None
depends_on = None

PROTECT = """
CREATE OR REPLACE FUNCTION sentinel.protect_job_outbox() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    privileged boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'outbox rows cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.run_id, NEW.task_id, NEW.task_version,
           NEW.task_type, NEW.input_hash, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.run_id, OLD.task_id, OLD.task_version,
           OLD.task_type, OLD.input_hash, OLD.created_at)
    THEN
        RAISE EXCEPTION 'outbox rows can only be marked dispatched once'
            USING ERRCODE = '23514';
    END IF;
    privileged := EXISTS (
        SELECT 1 FROM pg_class AS c JOIN pg_roles AS r ON r.oid = c.relowner
        WHERE c.oid = TG_RELID AND r.rolname = current_user
    ) OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = current_user AND rolsuper);
    IF OLD.dispatched_at IS NOT NULL AND NEW.dispatched_at IS NULL AND privileged THEN
        RETURN NEW;  -- re-dispatch after a resume
    END IF;
    IF OLD.dispatched_at IS NOT NULL OR NEW.dispatched_at IS NULL THEN
        RAISE EXCEPTION 'outbox rows can only be marked dispatched once'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

PREVIOUS_PROTECT = """
CREATE OR REPLACE FUNCTION sentinel.protect_job_outbox() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'outbox rows cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.run_id, NEW.task_id, NEW.task_version,
           NEW.task_type, NEW.input_hash, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.run_id, OLD.task_id, OLD.task_version,
           OLD.task_type, OLD.input_hash, OLD.created_at)
       OR OLD.dispatched_at IS NOT NULL OR NEW.dispatched_at IS NULL
    THEN
        RAISE EXCEPTION 'outbox rows can only be marked dispatched once'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

# Shared by the API (one engagement or run) and the operator's global resume (NULLs).
REDISPATCH_SQL = """
    UPDATE sentinel.job_outbox AS o
    SET dispatched_at = NULL
    FROM sentinel.tasks AS t
    WHERE o.task_id = t.id AND o.task_version = t.version
      AND t.state = 'queued' AND o.dispatched_at IS NOT NULL
"""

REDISPATCH = f"""
CREATE FUNCTION sentinel.redispatch_queued(p_engagement uuid, p_run uuid)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    org uuid := NULLIF(current_setting('sentinel.org_id', true), '')::uuid;
    actor uuid := NULLIF(current_setting('sentinel.user_id', true), '')::uuid;
    changed integer;
BEGIN
    IF org IS NULL OR actor IS NULL OR NOT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        WHERE m.org_id = org AND m.user_id = actor AND m.role = 'lead'
    ) THEN
        RAISE EXCEPTION 'permission_denied' USING ERRCODE = '42501';
    END IF;
    {REDISPATCH_SQL}
      AND t.org_id = org AND t.engagement_id = p_engagement
      AND (p_run IS NULL OR t.run_id = p_run);
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END
$body$
"""

SCOPE_ONCE = """
CREATE FUNCTION sentinel.bind_run_scope_once() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF OLD.scope_revision IS NOT NULL
       AND NEW.scope_revision IS DISTINCT FROM OLD.scope_revision THEN
        RAISE EXCEPTION 'run scope revision is write-once' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

GUARD = """
CREATE OR REPLACE FUNCTION sentinel.guard_run_open() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    run_state text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.state = OLD.state THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE'
       AND NEW.state NOT IN ('policy_check', 'awaiting_approval', 'queued', 'running') THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' THEN
        -- Waits for a halt in progress, then sees its outcome.
        SELECT r.state INTO run_state FROM sentinel.runs AS r
        WHERE r.id = NEW.run_id FOR SHARE;
    ELSE
        SELECT r.state INTO run_state FROM sentinel.runs AS r WHERE r.id = NEW.run_id;
    END IF;
    IF run_state IS NULL OR run_state NOT IN ('created', 'running') THEN
        RAISE EXCEPTION 'run_not_open' USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END
$body$
"""

PREVIOUS_GUARD = """
CREATE OR REPLACE FUNCTION sentinel.guard_run_open() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.state = OLD.state THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE'
       AND NEW.state NOT IN ('policy_check', 'awaiting_approval', 'queued', 'running') THEN
        RETURN NEW;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM sentinel.runs AS r
        WHERE r.id = NEW.run_id AND r.state IN ('created', 'running')
    ) THEN
        RAISE EXCEPTION 'run_not_open' USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.execute(PROTECT)
    op.execute(REDISPATCH)
    op.execute(
        "REVOKE ALL ON FUNCTION sentinel.redispatch_queued(uuid, uuid) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.redispatch_queued(uuid, uuid) "
        "TO sentinel_runtime"
    )
    op.execute(SCOPE_ONCE)
    op.execute("""
        CREATE TRIGGER run_scope_once BEFORE UPDATE OF scope_revision ON sentinel.runs
        FOR EACH ROW EXECUTE FUNCTION sentinel.bind_run_scope_once()
    """)
    op.execute(GUARD)
    # FOR SHARE on runs from the definer needs the owner to pass row security for it.
    op.execute("DROP POLICY run_guard_runs ON sentinel.runs")
    op.execute(
        "CREATE POLICY run_guard_runs ON sentinel.runs "
        "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
    )
    op.execute("ALTER TABLE sentinel.model_usage DROP CONSTRAINT fk_model_usage_run")
    op.execute(
        "ALTER TABLE sentinel.model_usage ADD CONSTRAINT ck_model_usage_run_engagement "
        "CHECK (run_id IS NULL OR engagement_id IS NOT NULL)"
    )
    op.execute(
        "ALTER TABLE sentinel.model_usage ADD CONSTRAINT fk_model_usage_run "
        "FOREIGN KEY (org_id, engagement_id, run_id) "
        "REFERENCES sentinel.runs (org_id, engagement_id, id)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sentinel.model_usage DROP CONSTRAINT fk_model_usage_run")
    op.execute(
        "ALTER TABLE sentinel.model_usage DROP CONSTRAINT ck_model_usage_run_engagement"
    )
    op.execute(
        "ALTER TABLE sentinel.model_usage ADD CONSTRAINT fk_model_usage_run "
        "FOREIGN KEY (run_id) REFERENCES sentinel.runs (id)"
    )
    op.execute("DROP POLICY run_guard_runs ON sentinel.runs")
    op.execute(
        "CREATE POLICY run_guard_runs ON sentinel.runs "
        "FOR SELECT TO CURRENT_USER USING (true)"
    )
    op.execute(PREVIOUS_GUARD)
    op.execute("DROP TRIGGER run_scope_once ON sentinel.runs")
    op.execute("DROP FUNCTION sentinel.bind_run_scope_once()")
    op.execute("DROP FUNCTION sentinel.redispatch_queued(uuid, uuid)")
    op.execute(PREVIOUS_PROTECT)
