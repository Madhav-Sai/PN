"""Durable runs and tasks with database-enforced lifecycles and append-only history.

The allowed transitions live in two reference tables; a BEFORE UPDATE trigger refuses
any other change, requires a reason and an advancing version, and a definer trigger
records every accepted transition. Identity columns are immutable; nothing is deleted.
"""

from alembic import op

revision = "0035_runs_tasks"
down_revision = "0034_embedding_versions"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"


def visible(table: str) -> str:
    return f"""
        org_id = {TENANT}
        AND EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {table}.org_id AND engagement.id = {table}.engagement_id
        )
    """


GUARD = """
CREATE FUNCTION sentinel.guard_lifecycle() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    rules text := TG_ARGV[0];
    allowed boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '% rows cannot be deleted', TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> TG_ARGV[1] OR NEW.version <> 1 THEN
            RAISE EXCEPTION 'new % must start as %', TG_TABLE_NAME, TG_ARGV[1]
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.id <> OLD.id OR NEW.org_id <> OLD.org_id OR NEW.engagement_id <> OLD.engagement_id
       OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at
    THEN
        RAISE EXCEPTION '% identity is immutable', TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;
    IF NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'stale % version', TG_TABLE_NAME USING ERRCODE = '40001';
    END IF;
    IF NEW.state = OLD.state THEN
        RAISE EXCEPTION 'a transition must change the state' USING ERRCODE = '23514';
    END IF;
    EXECUTE format('SELECT EXISTS (SELECT 1 FROM sentinel.%I WHERE from_state = $1 AND to_state = $2)', rules)
        INTO allowed USING OLD.state, NEW.state;
    IF NOT allowed THEN
        RAISE EXCEPTION 'invalid % transition', TG_TABLE_NAME USING ERRCODE = '23514';
    END IF;
    IF NEW.state_reason IS NULL OR length(btrim(NEW.state_reason)) = 0 THEN
        RAISE EXCEPTION 'a transition needs a reason' USING ERRCODE = '23514';
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END
$body$
"""

# Runs as the owner so the history table needs no runtime write grant.
HISTORY = """
CREATE FUNCTION sentinel.record_lifecycle() RETURNS trigger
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

APPEND_ONLY = """
CREATE FUNCTION sentinel.reject_lifecycle_change() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'lifecycle history is append-only' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    for table, values in (
        (
            "run_transition_rules",
            """('created', 'cancelled'),
        ('created', 'running'),
        ('paused', 'cancelled'),
        ('paused', 'running'),
        ('paused', 'stopped'),
        ('running', 'cancelled'),
        ('running', 'completed'),
        ('running', 'failed'),
        ('running', 'paused'),
        ('running', 'stopped')""",
        ),
        (
            "task_transition_rules",
            """('awaiting_approval', 'blocked'),
        ('awaiting_approval', 'cancelled'),
        ('awaiting_approval', 'expired'),
        ('awaiting_approval', 'queued'),
        ('awaiting_approval', 'rejected'),
        ('blocked', 'cancelled'),
        ('blocked', 'policy_check'),
        ('blocked', 'superseded'),
        ('evidence_collected', 'under_review'),
        ('failed_retryable', 'cancelled'),
        ('failed_retryable', 'failed_final'),
        ('failed_retryable', 'queued'),
        ('policy_check', 'awaiting_approval'),
        ('policy_check', 'blocked'),
        ('policy_check', 'queued'),
        ('policy_check', 'rejected'),
        ('proposed', 'cancelled'),
        ('proposed', 'policy_check'),
        ('proposed', 'superseded'),
        ('queued', 'blocked'),
        ('queued', 'cancelled'),
        ('queued', 'expired'),
        ('queued', 'running'),
        ('running', 'cancelled'),
        ('running', 'evidence_collected'),
        ('running', 'failed_final'),
        ('running', 'failed_retryable'),
        ('under_review', 'completed'),
        ('under_review', 'rejected')""",
        ),
    ):
        op.execute(f"""
            CREATE TABLE sentinel.{table} (
                from_state varchar(20) NOT NULL,
                to_state varchar(20) NOT NULL,
                PRIMARY KEY (from_state, to_state)
            )
        """)
        op.execute(f"INSERT INTO sentinel.{table} VALUES {values}")
        op.execute(f"GRANT SELECT ON sentinel.{table} TO sentinel_runtime")

    op.execute("""
        CREATE TABLE sentinel.runs (
            id uuid PRIMARY KEY,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            state varchar(20) NOT NULL DEFAULT 'created',
            state_reason varchar(500),
            version integer NOT NULL DEFAULT 1,
            purpose varchar(200) NOT NULL,
            created_by uuid NOT NULL REFERENCES sentinel.users (id),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_run_bound UNIQUE (org_id, engagement_id, id),
            CONSTRAINT fk_run_engagement FOREIGN KEY (org_id, engagement_id)
                REFERENCES sentinel.engagements (org_id, id),
            CONSTRAINT ck_run_state CHECK (state IN ('created', 'running', 'paused', 'completed', 'stopped', 'failed', 'cancelled')),
            CONSTRAINT ck_run_purpose CHECK (btrim(purpose) <> '')
        )
    """)
    op.execute("""
        CREATE TABLE sentinel.tasks (
            id uuid PRIMARY KEY,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            run_id uuid NOT NULL,
            task_type varchar(40) NOT NULL,
            input jsonb NOT NULL,
            input_hash varchar(64) NOT NULL,
            state varchar(20) NOT NULL DEFAULT 'proposed',
            state_reason varchar(500),
            version integer NOT NULL DEFAULT 1,
            superseded_by uuid REFERENCES sentinel.tasks (id),
            created_by uuid NOT NULL REFERENCES sentinel.users (id),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_task_bound UNIQUE (org_id, engagement_id, id),
            CONSTRAINT uq_task_input UNIQUE (run_id, task_type, input_hash),
            CONSTRAINT fk_task_run FOREIGN KEY (org_id, engagement_id, run_id)
                REFERENCES sentinel.runs (org_id, engagement_id, id),
            CONSTRAINT ck_task_state CHECK (state IN ('proposed', 'policy_check', 'awaiting_approval', 'queued', 'blocked', 'running', 'evidence_collected', 'under_review', 'completed', 'failed_retryable', 'failed_final', 'cancelled', 'rejected', 'expired', 'superseded')),
            CONSTRAINT ck_task_type CHECK (task_type IN ('draft_report', 'request_analyst_evidence', 'review_advisory_applicability', 'review_configuration_evidence', 'review_coverage', 'review_finding', 'review_inventory')),
            CONSTRAINT ck_task_input_hash CHECK (input_hash ~ '^[0-9a-f]{64}$'),
            CONSTRAINT ck_task_input CHECK (
                jsonb_typeof(input) = 'object' AND octet_length(input::text) <= 16384),
            CONSTRAINT ck_task_superseded CHECK ((state = 'superseded') = (superseded_by IS NOT NULL))
        )
    """)
    op.execute(
        "CREATE INDEX ix_sentinel_tasks_run_state ON sentinel.tasks (run_id, state)"
    )
    op.execute("""
        CREATE TABLE sentinel.lifecycle_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            object_type varchar(4) NOT NULL CHECK (object_type IN ('run', 'task')),
            object_id uuid NOT NULL,
            from_state varchar(20),
            to_state varchar(20) NOT NULL,
            reason varchar(500),
            version integer NOT NULL,
            actor_id uuid REFERENCES sentinel.users (id),
            at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_lifecycle_engagement FOREIGN KEY (org_id, engagement_id)
                REFERENCES sentinel.engagements (org_id, id)
        )
    """)
    op.execute(
        "CREATE INDEX ix_sentinel_lifecycle_object ON sentinel.lifecycle_events (object_id, id)"
    )
    op.execute(GUARD)
    op.execute(HISTORY)
    op.execute(APPEND_ONLY)
    op.execute("REVOKE ALL ON FUNCTION sentinel.record_lifecycle() FROM PUBLIC")
    for table, rules, initial, kind in (
        ("runs", "run_transition_rules", "created", "run"),
        ("tasks", "task_transition_rules", "proposed", "task"),
    ):
        op.execute(f"""
            CREATE TRIGGER {kind}_lifecycle_guard BEFORE INSERT OR UPDATE OR DELETE
            ON sentinel.{table} FOR EACH ROW
            EXECUTE FUNCTION sentinel.guard_lifecycle('{rules}', '{initial}')
        """)
        op.execute(f"""
            CREATE TRIGGER {kind}_lifecycle_history AFTER INSERT OR UPDATE ON sentinel.{table}
            FOR EACH ROW EXECUTE FUNCTION sentinel.record_lifecycle('{kind}')
        """)
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON sentinel.{table} TO sentinel_runtime")
        op.execute(f"""
            CREATE POLICY read_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING ({visible(table)})
        """)
        op.execute(f"""
            CREATE POLICY add_{table} ON sentinel.{table} FOR INSERT TO sentinel_runtime
            WITH CHECK ({visible(table)} AND created_by = {ACTOR})
        """)
        op.execute(f"""
            CREATE POLICY move_{table} ON sentinel.{table} FOR UPDATE TO sentinel_runtime
            USING ({visible(table)}) WITH CHECK ({visible(table)})
        """)
    op.execute(
        "GRANT INSERT (id, org_id, engagement_id, purpose, created_by) "
        "ON sentinel.runs TO sentinel_runtime"
    )
    op.execute(
        "GRANT UPDATE (state, state_reason, version) ON sentinel.runs TO sentinel_runtime"
    )
    op.execute(
        "GRANT INSERT (id, org_id, engagement_id, run_id, task_type, input, input_hash, "
        "state_reason, created_by) ON sentinel.tasks TO sentinel_runtime"
    )
    op.execute(
        "GRANT UPDATE (state, state_reason, version, superseded_by) "
        "ON sentinel.tasks TO sentinel_runtime"
    )
    op.execute("""
        CREATE TRIGGER lifecycle_events_append_only BEFORE UPDATE OR DELETE
        ON sentinel.lifecycle_events FOR EACH ROW
        EXECUTE FUNCTION sentinel.reject_lifecycle_change()
    """)
    # Written only by the definer trigger; readable within the tenant.
    op.execute("ALTER TABLE sentinel.lifecycle_events ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.lifecycle_events TO sentinel_runtime")
    op.execute(f"""
        CREATE POLICY read_lifecycle_events ON sentinel.lifecycle_events
        FOR SELECT TO sentinel_runtime USING ({visible("lifecycle_events")})
    """)


def downgrade() -> None:
    op.execute("DROP TABLE sentinel.lifecycle_events")
    op.execute("DROP TABLE sentinel.tasks")
    op.execute("DROP TABLE sentinel.runs")
    op.execute("DROP TABLE sentinel.task_transition_rules")
    op.execute("DROP TABLE sentinel.run_transition_rules")
    op.execute("DROP FUNCTION sentinel.reject_lifecycle_change()")
    op.execute("DROP FUNCTION sentinel.record_lifecycle()")
    op.execute("DROP FUNCTION sentinel.guard_lifecycle()")
