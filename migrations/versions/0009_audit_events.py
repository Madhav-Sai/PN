"""Append-only, hash-chained, tenant-scoped audit events."""

import sqlalchemy as sa
from alembic import op

revision = "0009_audit_events"
down_revision = "0008_approvals"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
GENESIS = "0" * 64

HASH = """
CREATE FUNCTION sentinel.audit_event_hash(
    previous_hash text, org_id uuid, sequence bigint, event_id uuid, actor_id uuid,
    action text, object_type text, object_id text, object_revision integer,
    outcome text, reason text, correlation_id uuid, event_time timestamptz
) RETURNS text
LANGUAGE sql STABLE SET search_path TO pg_catalog
AS $body$
    SELECT encode(sha256(convert_to(jsonb_build_array(
        previous_hash, org_id, sequence, event_id, actor_id, action, object_type,
        object_id, object_revision, outcome, reason, correlation_id,
        to_char(event_time AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
    )::text, 'UTF8')), 'hex')
$body$
"""

# Runs as the table owner so it can maintain the private chain head the API role cannot see.
CHAIN = f"""
CREATE FUNCTION sentinel.chain_audit_event() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    head_sequence bigint;
    head_hash text;
BEGIN
    INSERT INTO sentinel.audit_chain_heads (org_id, sequence, last_hash)
    VALUES (NEW.org_id, 0, '{GENESIS}')
    ON CONFLICT (org_id) DO NOTHING;
    SELECT sequence, last_hash INTO head_sequence, head_hash
    FROM sentinel.audit_chain_heads WHERE org_id = NEW.org_id FOR UPDATE;

    NEW.sequence := head_sequence + 1;
    NEW.previous_hash := head_hash;
    NEW.event_time := now();
    NEW.event_hash := sentinel.audit_event_hash(
        NEW.previous_hash, NEW.org_id, NEW.sequence, NEW.id, NEW.actor_id, NEW.action,
        NEW.object_type, NEW.object_id, NEW.object_revision, NEW.outcome, NEW.reason,
        NEW.correlation_id, NEW.event_time
    );
    UPDATE sentinel.audit_chain_heads
    SET sequence = NEW.sequence, last_hash = NEW.event_hash
    WHERE org_id = NEW.org_id;
    RETURN NEW;
END
$body$
"""

APPEND_ONLY = """
CREATE FUNCTION sentinel.reject_audit_change() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'audit events are append-only' USING ERRCODE = '23514';
END
$body$
"""

OWNER = f"sentinel.owns_organization({TENANT})"


def upgrade() -> None:
    op.create_table(
        "audit_chain_heads",
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            primary_key=True,
        ),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("last_hash", sa.String(64), nullable=False),
        schema="sentinel",
    )
    # No grants and no policies: only the definer trigger and administrators touch heads.
    op.execute("ALTER TABLE sentinel.audit_chain_heads ENABLE ROW LEVEL SECURITY")

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            nullable=False,
        ),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("object_type", sa.String(64), nullable=False),
        sa.Column("object_id", sa.String(128), nullable=False),
        sa.Column("object_revision", sa.Integer()),
        sa.Column("outcome", sa.String(7), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "event_time",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("previous_hash", sa.String(64), nullable=False),
        sa.Column("event_hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("org_id", "sequence", name="uq_audit_event_sequence"),
        sa.CheckConstraint("sequence >= 1", name="ck_audit_event_sequence"),
        sa.CheckConstraint(
            "action ~ '^[a-z]+(\\.[a-z_]+)+$'", name="ck_audit_event_action"
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'denied', 'failed')", name="ck_audit_event_outcome"
        ),
        sa.CheckConstraint(
            "event_hash ~ '^[0-9a-f]{64}$' AND previous_hash ~ '^[0-9a-f]{64}$'",
            name="ck_audit_event_hashes",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_audit_events_time",
        "audit_events",
        ["org_id", "event_time"],
        schema="sentinel",
    )
    op.execute(HASH)
    op.execute(CHAIN)
    op.execute(APPEND_ONLY)
    op.execute("REVOKE ALL ON FUNCTION sentinel.chain_audit_event() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER audit_event_chain BEFORE INSERT ON sentinel.audit_events
        FOR EACH ROW EXECUTE FUNCTION sentinel.chain_audit_event()
    """)
    op.execute("""
        CREATE TRIGGER audit_event_append_only
        BEFORE UPDATE OR DELETE ON sentinel.audit_events
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_audit_change()
    """)
    op.execute("""
        CREATE TRIGGER audit_event_no_truncate
        BEFORE TRUNCATE ON sentinel.audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION sentinel.reject_audit_change()
    """)

    op.execute("ALTER TABLE sentinel.audit_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.audit_events FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.audit_events TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (
            id, org_id, actor_id, action, object_type, object_id, object_revision,
            outcome, reason, correlation_id
        ) ON sentinel.audit_events TO sentinel_runtime
    """)
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.audit_event_hash("
        "text, uuid, bigint, uuid, uuid, text, text, text, integer, text, text, uuid, timestamptz"
        ") TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_audit ON sentinel.audit_events FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT} AND {OWNER})
    """)
    op.execute(f"""
        CREATE POLICY append_audit ON sentinel.audit_events FOR INSERT TO sentinel_runtime
        WITH CHECK (org_id = {TENANT} AND actor_id = {ACTOR})
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_event_no_truncate ON sentinel.audit_events")
    op.drop_table("audit_events", schema="sentinel")
    op.drop_table("audit_chain_heads", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.reject_audit_change()")
    op.execute("DROP FUNCTION sentinel.chain_audit_event()")
    op.execute(
        "DROP FUNCTION sentinel.audit_event_hash("
        "text, uuid, bigint, uuid, uuid, text, text, text, integer, text, text, uuid, timestamptz)"
    )
