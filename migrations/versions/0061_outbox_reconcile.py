"""Re-dispatch work whose dispatcher was lost (H-02).

`claim_jobs` marks an intent dispatched in the dispatcher's own transaction. If the
dispatcher then dies before any worker leases the task, the intent stays dispatched
and the queued task waits forever: the outbox is the queue, so nothing else would
ever offer it again.

`sentinel.reconcile_outbox(older_than)` (registered workers only) resets
`dispatched_at` on the current intent of every task that is still queued, was
dispatched longer ago than `older_than` (at least one minute), and has no live
lease. A worker that is merely slow holds a lease, so its task is never offered
twice; a task leased and finished meanwhile is no longer queued. Halted runs,
engagements and the global stop are respected: the next lease is refused as
before, so re-dispatching during a stop only re-offers work that cannot start.
"""

from alembic import op

revision = "0061_outbox_reconcile"
down_revision = "0060_retention"
branch_labels = None
depends_on = None

FUNCTION = """
CREATE FUNCTION sentinel.reconcile_outbox(p_older_than interval)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    changed integer;
BEGIN
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;
    IF p_older_than < interval '1 minute' THEN
        RAISE EXCEPTION 'reconcile_window_too_short' USING ERRCODE = '22023';
    END IF;
    UPDATE sentinel.job_outbox AS o
    SET dispatched_at = NULL
    FROM sentinel.tasks AS t
    WHERE o.task_id = t.id AND o.task_version = t.version
      AND t.state = 'queued'
      AND o.dispatched_at IS NOT NULL
      AND o.dispatched_at < now() - p_older_than
      AND NOT EXISTS (
          SELECT 1 FROM sentinel.task_leases AS l
          WHERE l.task_id = t.id AND l.released_at IS NULL
      );
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END
$body$;
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute("REVOKE ALL ON FUNCTION sentinel.reconcile_outbox(interval) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.reconcile_outbox(interval) "
        "TO sentinel_worker"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.reconcile_outbox(interval)")
