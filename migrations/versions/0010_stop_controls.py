"""Durable engagement and global stop controls."""

import sqlalchemy as sa
from alembic import op

revision = "0010_stop_controls"
down_revision = "0009_audit_events"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
LEAD = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND lead_id = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = engagements.org_id AND membership.user_id = engagements.lead_id
          AND membership.role = 'lead'
    )
"""
STOP_COLUMNS = "status, stop_flag, stopped_by, stopped_at, stop_reason, version"

ENGAGEMENT_GUARD = """
CREATE FUNCTION sentinel.protect_engagement() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'engagements cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.lead_id, NEW.name, NEW.assessment_type,
           NEW.idempotency_key, NEW.request_digest, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.lead_id, OLD.name, OLD.assessment_type,
           OLD.idempotency_key, OLD.request_digest, OLD.created_at)
    THEN
        RAISE EXCEPTION 'engagement identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'engagement version must advance by one' USING ERRCODE = '23514';
    END IF;

    IF OLD.status IN ('draft', 'active') AND NEW.status = 'stopped' THEN
        NEW.stopped_at := now();
        RETURN NEW;
    END IF;
    -- Resuming returns to draft; the caller must also revoke the approved scope.
    IF OLD.status = 'stopped' AND NEW.status = 'draft'
       AND NEW.stopped_by IS NULL AND NEW.stop_reason IS NULL
    THEN
        NEW.stopped_at := NULL;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'invalid engagement transition' USING ERRCODE = '23514';
END
$body$
"""

CONTROL_GUARD = """
CREATE FUNCTION sentinel.record_global_stop() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'the global control row cannot be deleted' USING ERRCODE = '23514';
    END IF;
    NEW.changed_at := now();
    INSERT INTO sentinel.global_control_events (stopped, reason, changed_by, changed_at)
    VALUES (NEW.stopped, NEW.reason, NEW.changed_by, NEW.changed_at);
    RETURN NEW;
END
$body$
"""

APPEND_ONLY = """
CREATE FUNCTION sentinel.reject_control_event_change() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'global control history is append-only' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    for column in (
        sa.Column("stopped_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
        sa.Column("stop_reason", sa.String(500)),
    ):
        op.add_column("engagements", column, schema="sentinel")
    op.create_check_constraint(
        "ck_engagement_stop_state",
        "engagements",
        "(status = 'stopped') = stop_flag AND (stop_flag = (stopped_by IS NOT NULL)) "
        "AND (stop_flag = (stopped_at IS NOT NULL)) "
        "AND (stop_flag = (stop_reason IS NOT NULL AND btrim(stop_reason) <> ''))",
        schema="sentinel",
    )
    op.execute(ENGAGEMENT_GUARD)
    op.execute("""
        CREATE TRIGGER engagement_guard BEFORE UPDATE OR DELETE ON sentinel.engagements
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_engagement()
    """)
    op.execute(
        f"GRANT UPDATE ({STOP_COLUMNS}) ON sentinel.engagements TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY control_own_engagement ON sentinel.engagements
        FOR UPDATE TO sentinel_runtime
        USING ({LEAD})
        WITH CHECK ({LEAD} AND (stopped_by IS NULL OR stopped_by = {ACTOR}))
    """)

    op.create_table(
        "global_controls",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("stopped", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.Column("changed_by", sa.String(128), nullable=False),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("id = 1", name="ck_global_control_singleton"),
        sa.CheckConstraint(
            "NOT stopped OR (reason IS NOT NULL AND btrim(reason) <> '')",
            name="ck_global_control_reason",
        ),
        schema="sentinel",
    )
    op.create_table(
        "global_control_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("stopped", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.Column("changed_by", sa.String(128), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        schema="sentinel",
    )
    op.execute(CONTROL_GUARD)
    op.execute(APPEND_ONLY)
    op.execute("""
        CREATE TRIGGER global_control_history
        BEFORE INSERT OR UPDATE OR DELETE ON sentinel.global_controls
        FOR EACH ROW EXECUTE FUNCTION sentinel.record_global_stop()
    """)
    op.execute("""
        CREATE TRIGGER global_control_events_append_only
        BEFORE UPDATE OR DELETE ON sentinel.global_control_events
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_control_event_change()
    """)
    op.execute(
        "INSERT INTO sentinel.global_controls (id, stopped, changed_by) "
        "VALUES (1, false, 'migration')"
    )
    # The API role may read the switch but only the operator's database login may change it.
    op.execute("GRANT SELECT ON sentinel.global_controls TO sentinel_runtime")


def downgrade() -> None:
    op.drop_table("global_control_events", schema="sentinel")
    op.drop_table("global_controls", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.reject_control_event_change()")
    op.execute("DROP FUNCTION sentinel.record_global_stop()")
    op.execute("DROP POLICY control_own_engagement ON sentinel.engagements")
    op.execute(
        f"REVOKE UPDATE ({STOP_COLUMNS}) ON sentinel.engagements FROM sentinel_runtime"
    )
    op.execute("DROP TRIGGER engagement_guard ON sentinel.engagements")
    op.execute("DROP FUNCTION sentinel.protect_engagement()")
    op.drop_constraint(
        "ck_engagement_stop_state", "engagements", schema="sentinel", type_="check"
    )
    for column in ("stop_reason", "stopped_at", "stopped_by"):
        op.drop_column("engagements", column, schema="sentinel")
