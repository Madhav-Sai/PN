"""Worker service identities and fenced task leases.

Each worker is registered by the operator against its own database login (members of
the `sentinel_worker` group). Workers never read or write tenant tables directly: they
call definer functions that check the caller's login, the task state and the lease. A
task has at most one active lease; a lease that is released or past its expiry can no
longer heartbeat or finish, so a stalled worker cannot overwrite a recovered task.
Expired leases are recovered by moving the task to failed_retryable.
"""

from alembic import op

revision = "0037_worker_leases"
down_revision = "0036_job_outbox"
branch_labels = None
depends_on = None

WORKER = """
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;
"""

FUNCTIONS = f"""
CREATE FUNCTION sentinel.acquire_lease(p_task uuid, p_ttl_seconds integer)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    task record;
    lease uuid := gen_random_uuid();
BEGIN
    {WORKER}
    IF p_ttl_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid_lease_ttl' USING ERRCODE = '22023';
    END IF;
    -- Shared hold on the global stop, as the API does, so a stop cannot race a lease.
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('sentinel.global-stop', 0));
    IF EXISTS (SELECT 1 FROM sentinel.global_controls WHERE stopped) THEN
        RAISE EXCEPTION 'global_stop' USING ERRCODE = '55000';
    END IF;
    SELECT t.id, t.org_id, t.engagement_id, t.state, t.version INTO task
    FROM sentinel.tasks AS t WHERE t.id = p_task FOR UPDATE;
    IF NOT FOUND OR task.state <> 'queued' THEN
        RAISE EXCEPTION 'task_not_queued' USING ERRCODE = '55000';
    END IF;
    IF EXISTS (
        SELECT 1 FROM sentinel.engagements AS e
        WHERE e.org_id = task.org_id AND e.id = task.engagement_id
          AND (e.stop_flag OR e.status IN ('stopped', 'closed'))
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'engagement_stopped' USING ERRCODE = '55000';
    END IF;
    UPDATE sentinel.tasks
    SET state = 'running', state_reason = 'leased', version = task.version + 1
    WHERE id = task.id;
    INSERT INTO sentinel.task_leases
        (id, task_id, org_id, engagement_id, worker_id, task_version, expires_at)
    VALUES
        (lease, task.id, task.org_id, task.engagement_id, worker, task.version + 1,
         now() + make_interval(secs => p_ttl_seconds));
    UPDATE sentinel.workers SET last_seen_at = now() WHERE id = worker;
    RETURN lease;
END
$body$;

CREATE FUNCTION sentinel.heartbeat_lease(p_lease uuid, p_ttl_seconds integer)
RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    until timestamptz;
BEGIN
    {WORKER}
    IF p_ttl_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid_lease_ttl' USING ERRCODE = '22023';
    END IF;
    UPDATE sentinel.task_leases
    SET heartbeat_at = now(), expires_at = now() + make_interval(secs => p_ttl_seconds)
    WHERE id = p_lease AND worker_id = worker AND released_at IS NULL AND expires_at > now()
    RETURNING expires_at INTO until;
    IF until IS NULL THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    UPDATE sentinel.workers SET last_seen_at = now() WHERE id = worker;
    RETURN until;
END
$body$;

CREATE FUNCTION sentinel.leased_task(p_lease uuid)
RETURNS TABLE (task_id uuid, org_id uuid, engagement_id uuid, task_type text, input jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
BEGIN
    {WORKER}
    RETURN QUERY
    SELECT t.id, t.org_id, t.engagement_id, t.task_type::text, t.input
    FROM sentinel.task_leases AS l JOIN sentinel.tasks AS t ON t.id = l.task_id
    WHERE l.id = p_lease AND l.worker_id = worker AND l.released_at IS NULL
      AND l.expires_at > now();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
END
$body$;

CREATE FUNCTION sentinel.finish_lease(p_lease uuid, p_outcome text, p_reason text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
BEGIN
    {WORKER}
    IF p_outcome NOT IN ('evidence_collected', 'failed_retryable', 'failed_final') THEN
        RAISE EXCEPTION 'invalid_lease_outcome' USING ERRCODE = '22023';
    END IF;
    IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid_reason' USING ERRCODE = '22023';
    END IF;
    SELECT l.id, l.task_id, l.task_version INTO lease
    FROM sentinel.task_leases AS l
    WHERE l.id = p_lease AND l.worker_id = worker AND l.released_at IS NULL
      AND l.expires_at > now()
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    -- Fencing: the task must still be at the version this lease created.
    UPDATE sentinel.tasks
    SET state = p_outcome, state_reason = p_reason, version = lease.task_version + 1
    WHERE id = lease.task_id AND version = lease.task_version AND state = 'running';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    UPDATE sentinel.task_leases SET released_at = now(), outcome = p_outcome
    WHERE id = lease.id;
END
$body$;

CREATE FUNCTION sentinel.recover_expired_leases()
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
    recovered integer := 0;
BEGIN
    {WORKER}
    FOR lease IN
        SELECT l.id, l.task_id, l.task_version FROM sentinel.task_leases AS l
        WHERE l.released_at IS NULL AND l.expires_at <= now()
        ORDER BY l.expires_at
        FOR UPDATE SKIP LOCKED
    LOOP
        UPDATE sentinel.task_leases SET released_at = now(), outcome = 'expired'
        WHERE id = lease.id;
        UPDATE sentinel.tasks
        SET state = 'failed_retryable', state_reason = 'lease expired',
            version = lease.task_version + 1
        WHERE id = lease.task_id AND version = lease.task_version AND state = 'running';
        recovered := recovered + 1;
    END LOOP;
    RETURN recovered;
END
$body$;
"""

NAMES = (
    "acquire_lease(uuid, integer)",
    "heartbeat_lease(uuid, integer)",
    "leased_task(uuid)",
    "finish_lease(uuid, text, text)",
    "recover_expired_leases()",
)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE sentinel.workers (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name varchar(64) NOT NULL UNIQUE,
            login varchar(63) NOT NULL UNIQUE,
            disabled boolean NOT NULL DEFAULT false,
            registered_at timestamptz NOT NULL DEFAULT now(),
            last_seen_at timestamptz,
            CONSTRAINT ck_worker_name CHECK (name ~ '^[a-z0-9][a-z0-9-]{0,63}$')
        )
    """)
    op.execute("""
        CREATE TABLE sentinel.task_leases (
            id uuid PRIMARY KEY,
            task_id uuid NOT NULL,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            worker_id uuid NOT NULL REFERENCES sentinel.workers (id),
            task_version integer NOT NULL,
            acquired_at timestamptz NOT NULL DEFAULT now(),
            heartbeat_at timestamptz,
            expires_at timestamptz NOT NULL,
            released_at timestamptz,
            outcome varchar(20),
            CONSTRAINT fk_task_lease_task FOREIGN KEY (org_id, engagement_id, task_id)
                REFERENCES sentinel.tasks (org_id, engagement_id, id),
            CONSTRAINT ck_task_lease_outcome CHECK (
                (released_at IS NULL) = (outcome IS NULL)
                AND (outcome IS NULL OR outcome IN
                     ('evidence_collected', 'failed_retryable', 'failed_final', 'expired')))
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_task_lease_active ON sentinel.task_leases (task_id) "
        "WHERE released_at IS NULL"
    )
    op.execute(FUNCTIONS)
    for name in NAMES:
        op.execute(f"REVOKE ALL ON FUNCTION sentinel.{name} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION sentinel.{name} TO sentinel_worker")
    op.execute("GRANT USAGE ON SCHEMA sentinel TO sentinel_worker")
    # Tenants can see leases on their own tasks; workers see only their own row.
    # Written only by the definer functions (the owner), so row security is enabled but
    # not forced on these two tables.
    for table in ("workers", "task_leases"):
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
    # tasks and engagements force row security even for their owner; the definer
    # functions run as the owner and need explicit policies there.
    op.execute(
        "CREATE POLICY lease_functions_tasks ON sentinel.tasks "
        "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
    )
    op.execute(
        "CREATE POLICY lease_functions_engagements ON sentinel.engagements "
        "FOR SELECT TO CURRENT_USER USING (true)"
    )
    op.execute("GRANT SELECT ON sentinel.task_leases TO sentinel_runtime")
    op.execute("""
        CREATE POLICY read_task_leases ON sentinel.task_leases FOR SELECT TO sentinel_runtime
        USING (org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid)
    """)
    op.execute("GRANT SELECT ON sentinel.workers TO sentinel_worker")
    op.execute("""
        CREATE POLICY read_own_worker ON sentinel.workers FOR SELECT TO sentinel_worker
        USING (login = session_user)
    """)
    # Dispatchers run on worker logins and claim outbox intents.
    op.execute(
        "GRANT SELECT, UPDATE (dispatched_at) ON sentinel.job_outbox TO sentinel_worker"
    )
    op.execute(
        "CREATE POLICY dispatch_job_outbox ON sentinel.job_outbox "
        "FOR ALL TO sentinel_worker USING (true) WITH CHECK (true)"
    )


def downgrade() -> None:
    op.execute("DROP POLICY lease_functions_engagements ON sentinel.engagements")
    op.execute("DROP POLICY lease_functions_tasks ON sentinel.tasks")
    op.execute("DROP POLICY dispatch_job_outbox ON sentinel.job_outbox")
    op.execute("REVOKE ALL ON sentinel.job_outbox FROM sentinel_worker")
    for name in NAMES:
        op.execute(f"DROP FUNCTION sentinel.{name}")
    op.execute("DROP TABLE sentinel.task_leases")
    op.execute("DROP TABLE sentinel.workers")
    op.execute("REVOKE USAGE ON SCHEMA sentinel FROM sentinel_worker")
