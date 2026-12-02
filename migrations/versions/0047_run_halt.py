"""No work starts in a run that is not open.

`sentinel.guard_run_open()` refuses, with `run_not_open`, to insert a task into a run
that is not `created` or `running`, or to move a task into `policy_check`,
`awaiting_approval`, `queued` or `running` there. Leasing a task moves it to
`running`, so a paused, stopped, cancelled, failed or completed run never gets a new
lease, whichever code path asks. The run row is read without a lock: cancellation
locks the run and then its tasks, while leasing locks only the task, so the two never
wait on each other in a cycle.
"""

from alembic import op

revision = "0047_run_halt"
down_revision = "0046_run_limits"
branch_labels = None
depends_on = None

GUARD = """
CREATE FUNCTION sentinel.guard_run_open() RETURNS trigger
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
    op.execute(GUARD)
    op.execute("REVOKE ALL ON FUNCTION sentinel.guard_run_open() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER task_run_open BEFORE INSERT OR UPDATE OF state ON sentinel.tasks
        FOR EACH ROW EXECUTE FUNCTION sentinel.guard_run_open()
    """)
    # The definer runs as the owner; runs forces row security.
    op.execute(
        "CREATE POLICY run_guard_runs ON sentinel.runs "
        "FOR SELECT TO CURRENT_USER USING (true)"
    )


def downgrade() -> None:
    op.execute("DROP POLICY run_guard_runs ON sentinel.runs")
    op.execute("DROP TRIGGER task_run_open ON sentinel.tasks")
    op.execute("DROP FUNCTION sentinel.guard_run_open()")
