"""Run events readable in commit order, for the SSE stream.

`lifecycle_events` already records every run and task transition. This adds:
* `run_id`, so one run's events (its own and its tasks') are read with one index;
* `txid`, the inserting transaction (`pg_current_xact_id()`).

Identity ids are handed out in insertion order, not commit order, so a cursor on `id`
alone could skip an event whose transaction commits after a later one was delivered.
Readers deliver only events of transactions older than every transaction still in
progress (`txid < pg_snapshot_xmin(pg_current_snapshot())`) and page on
`(txid, id)`: no event can later appear before the cursor.
"""

from alembic import op

revision = "0049_run_events"
down_revision = "0048_run_scope"
branch_labels = None
depends_on = None

HISTORY = """
CREATE OR REPLACE FUNCTION sentinel.record_lifecycle() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    INSERT INTO sentinel.lifecycle_events
        (org_id, engagement_id, run_id, object_type, object_id, from_state, to_state,
         reason, version, actor_id)
    VALUES
        (NEW.org_id, NEW.engagement_id,
         CASE WHEN TG_ARGV[0] = 'run' THEN NEW.id
              ELSE (to_jsonb(NEW) ->> 'run_id')::uuid END,
         TG_ARGV[0], NEW.id,
         CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.state END, NEW.state,
         NEW.state_reason, NEW.version,
         NULLIF(current_setting('sentinel.user_id', true), '')::uuid);
    RETURN NULL;
END
$body$
"""

PREVIOUS = """
CREATE OR REPLACE FUNCTION sentinel.record_lifecycle() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    INSERT INTO sentinel.lifecycle_events
        (org_id, engagement_id, object_type, object_id, from_state, to_state, reason,
         version, actor_id)
    VALUES
        (NEW.org_id, NEW.engagement_id, TG_ARGV[0], NEW.id,
         CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE OLD.state END, NEW.state,
         NEW.state_reason, NEW.version,
         NULLIF(current_setting('sentinel.user_id', true), '')::uuid);
    RETURN NULL;
END
$body$
"""


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.lifecycle_events ADD COLUMN run_id uuid")
    op.execute(
        "ALTER TABLE sentinel.lifecycle_events ADD COLUMN txid xid8 NOT NULL "
        "DEFAULT pg_current_xact_id()"
    )
    # Backfill the run of existing events; the history is otherwise append-only.
    op.execute(
        "ALTER TABLE sentinel.lifecycle_events DISABLE TRIGGER "
        "lifecycle_events_append_only"
    )
    op.execute("""
        UPDATE sentinel.lifecycle_events AS e
        SET run_id = CASE WHEN e.object_type = 'run' THEN e.object_id
                          ELSE (SELECT t.run_id FROM sentinel.tasks AS t
                                WHERE t.id = e.object_id) END
    """)
    op.execute(
        "ALTER TABLE sentinel.lifecycle_events ENABLE TRIGGER "
        "lifecycle_events_append_only"
    )
    op.execute("ALTER TABLE sentinel.lifecycle_events ALTER COLUMN run_id SET NOT NULL")
    op.execute(
        "CREATE INDEX ix_sentinel_lifecycle_run "
        "ON sentinel.lifecycle_events (run_id, txid, id)"
    )
    op.execute(HISTORY)


def downgrade() -> None:
    op.execute(PREVIOUS)
    op.execute("DROP INDEX sentinel.ix_sentinel_lifecycle_run")
    op.execute("ALTER TABLE sentinel.lifecycle_events DROP COLUMN txid")
    op.execute("ALTER TABLE sentinel.lifecycle_events DROP COLUMN run_id")
