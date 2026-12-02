"""Durable LangGraph checkpoints, isolated per tenant.

The tables are LangGraph's own Postgres checkpoint layout (langgraph-checkpoint-postgres
3.2, migrations 0-9), created here in a separate `sentinel_graph` schema so the
application role never needs DDL and `setup()` is never called at runtime. Threads are
named `<org_id>:<run_id>`; forced row security limits every table to the threads of the
organisation set in `sentinel.org_id`. Checkpoints hold domain references only (see
packages/agent/state.py); evidence and artifacts stay in their own tables.
"""

from alembic import op

revision = "0040_graph_checkpoints"
down_revision = "0039_live_leases"
branch_labels = None
depends_on = None

TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
OWN_THREAD = (
    "split_part(thread_id, ':', 1) = "
    "NULLIF(current_setting('sentinel.org_id', true), '')"
)


def upgrade() -> None:
    op.execute("CREATE SCHEMA sentinel_graph")
    op.execute("""
        CREATE TABLE sentinel_graph.checkpoint_migrations (v integer PRIMARY KEY)
    """)
    op.execute("""
        CREATE TABLE sentinel_graph.checkpoints (
            thread_id text NOT NULL,
            checkpoint_ns text NOT NULL DEFAULT '',
            checkpoint_id text NOT NULL,
            parent_checkpoint_id text,
            type text,
            checkpoint jsonb NOT NULL,
            metadata jsonb NOT NULL DEFAULT '{}',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
        )
    """)
    op.execute("""
        CREATE TABLE sentinel_graph.checkpoint_blobs (
            thread_id text NOT NULL,
            checkpoint_ns text NOT NULL DEFAULT '',
            channel text NOT NULL,
            version text NOT NULL,
            type text NOT NULL,
            blob bytea,
            PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
        )
    """)
    op.execute("""
        CREATE TABLE sentinel_graph.checkpoint_writes (
            thread_id text NOT NULL,
            checkpoint_ns text NOT NULL DEFAULT '',
            checkpoint_id text NOT NULL,
            task_id text NOT NULL,
            idx integer NOT NULL,
            channel text NOT NULL,
            type text,
            blob bytea NOT NULL,
            task_path text NOT NULL DEFAULT '',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
        )
    """)
    for table in TABLES:
        op.execute(
            f"CREATE INDEX {table}_thread_id_idx ON sentinel_graph.{table} (thread_id)"
        )
    # Mark LangGraph's migrations 0-9 as applied so its setup() has nothing to do.
    op.execute(
        "INSERT INTO sentinel_graph.checkpoint_migrations (v) "
        "SELECT generate_series(0, 9)"
    )
    op.execute("GRANT USAGE ON SCHEMA sentinel_graph TO sentinel_runtime")
    op.execute(
        "GRANT SELECT ON sentinel_graph.checkpoint_migrations TO sentinel_runtime"
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE sentinel_graph.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel_graph.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON sentinel_graph.{table} "
            "TO sentinel_runtime"
        )
        op.execute(f"""
            CREATE POLICY own_threads ON sentinel_graph.{table} FOR ALL
            TO sentinel_runtime USING ({OWN_THREAD}) WITH CHECK ({OWN_THREAD})
        """)


def downgrade() -> None:
    op.execute("DROP SCHEMA sentinel_graph CASCADE")
