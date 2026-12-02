"""Per-run limits enforced by the database.

* `model_usage.run_id` attributes model calls to the run that made them, so a run's
  token spend can be capped.
* A run holds at most `MAX_TASKS_PER_RUN` tasks: inserting one more raises
  `run_job_limit`, whatever code path proposes it.
"""

from alembic import op

revision = "0046_run_limits"
down_revision = "0045_task_approval_binding"
branch_labels = None
depends_on = None

MAX_TASKS_PER_RUN = 500

JOB_LIMIT = f"""
CREATE FUNCTION sentinel.limit_run_tasks() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    -- Serialise inserts per run so concurrent proposals cannot overshoot the cap.
    PERFORM pg_advisory_xact_lock(hashtextextended('sentinel.run-tasks:' || NEW.run_id, 0));
    IF (SELECT count(*) FROM sentinel.tasks WHERE run_id = NEW.run_id)
       >= {MAX_TASKS_PER_RUN} THEN
        RAISE EXCEPTION 'run_job_limit' USING ERRCODE = '54000';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.model_usage ADD COLUMN run_id uuid")
    op.execute(
        "ALTER TABLE sentinel.model_usage ADD CONSTRAINT fk_model_usage_run "
        "FOREIGN KEY (run_id) REFERENCES sentinel.runs (id)"
    )
    op.execute(
        "CREATE INDEX ix_sentinel_model_usage_run ON sentinel.model_usage (run_id) "
        "WHERE run_id IS NOT NULL"
    )
    op.execute("GRANT INSERT (run_id) ON sentinel.model_usage TO sentinel_runtime")
    op.execute(JOB_LIMIT)
    op.execute("REVOKE ALL ON FUNCTION sentinel.limit_run_tasks() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER task_run_limit BEFORE INSERT ON sentinel.tasks
        FOR EACH ROW EXECUTE FUNCTION sentinel.limit_run_tasks()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER task_run_limit ON sentinel.tasks")
    op.execute("DROP FUNCTION sentinel.limit_run_tasks()")
    op.execute("REVOKE INSERT (run_id) ON sentinel.model_usage FROM sentinel_runtime")
    op.execute("DROP INDEX sentinel.ix_sentinel_model_usage_run")
    op.execute("ALTER TABLE sentinel.model_usage DROP CONSTRAINT fk_model_usage_run")
    op.execute("ALTER TABLE sentinel.model_usage DROP COLUMN run_id")
