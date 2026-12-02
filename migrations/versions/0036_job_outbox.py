"""Transactional outbox: queuing a task writes its job intent in the same transaction.

A trigger on tasks inserts one outbox row whenever a task enters 'queued', so the state
change and the job intent commit or roll back together no matter which code path moved
the task. Dispatchers claim rows with SKIP LOCKED; a row is dispatched at most once per
(task, version). Rows are never deleted or rewritten except to mark them dispatched.
"""

from alembic import op

revision = "0036_job_outbox"
down_revision = "0035_runs_tasks"
branch_labels = None
depends_on = None

ENQUEUE = """
CREATE FUNCTION sentinel.enqueue_task_job() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    INSERT INTO sentinel.job_outbox
        (org_id, engagement_id, run_id, task_id, task_version, task_type, input_hash)
    VALUES
        (NEW.org_id, NEW.engagement_id, NEW.run_id, NEW.id, NEW.version, NEW.task_type,
         NEW.input_hash);
    RETURN NULL;
END
$body$
"""

PROTECT = """
CREATE FUNCTION sentinel.protect_job_outbox() RETURNS trigger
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


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sentinel.job_outbox (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            run_id uuid NOT NULL,
            task_id uuid NOT NULL,
            task_version integer NOT NULL,
            task_type varchar(40) NOT NULL,
            input_hash varchar(64) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            dispatched_at timestamptz,
            CONSTRAINT uq_job_outbox_task_version UNIQUE (task_id, task_version),
            CONSTRAINT fk_job_outbox_task FOREIGN KEY (org_id, engagement_id, task_id)
                REFERENCES sentinel.tasks (org_id, engagement_id, id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_sentinel_job_outbox_pending ON sentinel.job_outbox (id) "
        "WHERE dispatched_at IS NULL"
    )
    op.execute(ENQUEUE)
    op.execute(PROTECT)
    op.execute("REVOKE ALL ON FUNCTION sentinel.enqueue_task_job() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER task_enqueue_job AFTER UPDATE OF state ON sentinel.tasks
        FOR EACH ROW WHEN (NEW.state = 'queued' AND OLD.state <> 'queued')
        EXECUTE FUNCTION sentinel.enqueue_task_job()
    """)
    op.execute("""
        CREATE TRIGGER job_outbox_guard BEFORE UPDATE OR DELETE ON sentinel.job_outbox
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_job_outbox()
    """)
    # The API role can see its tenant's intents but never write or dispatch them.
    op.execute("ALTER TABLE sentinel.job_outbox ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.job_outbox TO sentinel_runtime")
    op.execute("""
        CREATE POLICY read_job_outbox ON sentinel.job_outbox FOR SELECT TO sentinel_runtime
        USING (org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid)
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER task_enqueue_job ON sentinel.tasks")
    op.execute("DROP TABLE sentinel.job_outbox")
    op.execute("DROP FUNCTION sentinel.protect_job_outbox()")
    op.execute("DROP FUNCTION sentinel.enqueue_task_job()")
