"""Stops and cancellation reach workers that already hold a lease.

Before this, only acquiring a lease checked the global and engagement stops. Now every
worker call takes the shared global-stop lock and re-checks: the global stop, the
engagement stop, and that the task is still running at the version the lease created.
While a stop is active a worker can only report failure (finish with failed_*); it can
no longer heartbeat, read its input, record evidence or submit a result. When a task
leaves 'running' by any other path (for example an analyst cancels it), its active
lease is released as 'revoked'. Expiry is checked against the wall clock rather than
the transaction start, so a long transaction cannot outlive its lease.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op

revision = "0039_live_leases"
down_revision = "0038_task_results"
branch_labels = None
depends_on = None

WORKER = """
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;
"""

# Sets `lease` and `halted` (a global or engagement stop is active).
LIVE = """
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('sentinel.global-stop', 0));
    SELECT l.id, l.task_id, l.org_id, l.engagement_id, l.task_version INTO lease
    FROM sentinel.task_leases AS l
    JOIN sentinel.tasks AS t
      ON t.id = l.task_id AND t.version = l.task_version AND t.state = 'running'
    WHERE l.id = p_lease AND l.worker_id = worker AND l.released_at IS NULL
      AND l.expires_at > clock_timestamp()
    FOR UPDATE OF l;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    halted := EXISTS (SELECT 1 FROM sentinel.global_controls WHERE stopped)
        OR EXISTS (
            SELECT 1 FROM sentinel.engagements AS e
            WHERE e.org_id = lease.org_id AND e.id = lease.engagement_id
              AND (e.stop_flag OR e.status IN ('stopped', 'closed'))
        );
"""

HALT = """
    IF halted THEN
        RAISE EXCEPTION 'stopped' USING ERRCODE = '55000';
    END IF;
"""

FUNCTIONS = f"""
CREATE OR REPLACE FUNCTION sentinel.heartbeat_lease(p_lease uuid, p_ttl_seconds integer)
RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
    halted boolean;
    until timestamptz;
BEGIN
    {WORKER}
    IF p_ttl_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid_lease_ttl' USING ERRCODE = '22023';
    END IF;
    {LIVE}
    {HALT}
    UPDATE sentinel.task_leases
    SET heartbeat_at = clock_timestamp(),
        expires_at = clock_timestamp() + make_interval(secs => p_ttl_seconds)
    WHERE id = lease.id
    RETURNING expires_at INTO until;
    UPDATE sentinel.workers SET last_seen_at = clock_timestamp() WHERE id = worker;
    RETURN until;
END
$body$;

CREATE OR REPLACE FUNCTION sentinel.leased_task(p_lease uuid)
RETURNS TABLE (task_id uuid, org_id uuid, engagement_id uuid, task_type text, input jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
    halted boolean;
BEGIN
    {WORKER}
    {LIVE}
    {HALT}
    RETURN QUERY
    SELECT t.id, t.org_id, t.engagement_id, t.task_type::text, t.input
    FROM sentinel.tasks AS t WHERE t.id = lease.task_id;
END
$body$;

CREATE OR REPLACE FUNCTION sentinel.finish_lease(p_lease uuid, p_outcome text, p_reason text)
RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
    halted boolean;
BEGIN
    {WORKER}
    IF p_outcome NOT IN ('evidence_collected', 'failed_retryable', 'failed_final') THEN
        RAISE EXCEPTION 'invalid_lease_outcome' USING ERRCODE = '22023';
    END IF;
    IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid_reason' USING ERRCODE = '22023';
    END IF;
    {LIVE}
    IF halted AND p_outcome = 'evidence_collected' THEN
        RAISE EXCEPTION 'stopped' USING ERRCODE = '55000';
    END IF;
    -- Release first so the revoke trigger on tasks sees no active lease.
    UPDATE sentinel.task_leases SET released_at = clock_timestamp(), outcome = p_outcome
    WHERE id = lease.id;
    UPDATE sentinel.tasks
    SET state = p_outcome, state_reason = p_reason, version = lease.task_version + 1
    WHERE id = lease.task_id;
END
$body$;

CREATE OR REPLACE FUNCTION sentinel.submit_result(p_lease uuid, p_result jsonb, p_reason text)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
    halted boolean;
    digest text;
    stored text;
BEGIN
    {WORKER}
    IF p_result IS NULL OR jsonb_typeof(p_result) <> 'object'
       OR octet_length(p_result::text) > 65536 THEN
        RAISE EXCEPTION 'invalid_result' USING ERRCODE = '22023';
    END IF;
    IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid_reason' USING ERRCODE = '22023';
    END IF;
    digest := encode(sha256(convert_to(p_result::text, 'UTF8')), 'hex');
    -- An identical redelivery to the lease that stored the result is acknowledged.
    SELECT r.result_sha256 INTO stored
    FROM sentinel.task_results AS r
    JOIN sentinel.task_leases AS l ON l.id = r.lease_id
    WHERE r.lease_id = p_lease AND l.worker_id = worker;
    IF stored IS NOT NULL THEN
        IF stored = digest THEN
            RETURN 'duplicate';
        END IF;
        RAISE EXCEPTION 'result_conflict' USING ERRCODE = '23505';
    END IF;
    {LIVE}
    {HALT}
    IF EXISTS (SELECT 1 FROM sentinel.task_results WHERE task_id = lease.task_id) THEN
        RAISE EXCEPTION 'result_conflict' USING ERRCODE = '23505';
    END IF;
    UPDATE sentinel.task_leases
    SET released_at = clock_timestamp(), outcome = 'evidence_collected'
    WHERE id = lease.id;
    UPDATE sentinel.tasks
    SET state = 'evidence_collected', state_reason = p_reason,
        version = lease.task_version + 1
    WHERE id = lease.task_id;
    INSERT INTO sentinel.task_results
        (task_id, org_id, engagement_id, lease_id, result, result_sha256)
    VALUES (lease.task_id, lease.org_id, lease.engagement_id, lease.id, p_result, digest);
    RETURN 'stored';
END
$body$;

CREATE FUNCTION sentinel.revoke_task_lease() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    UPDATE sentinel.task_leases
    SET released_at = clock_timestamp(), outcome = 'revoked'
    WHERE task_id = NEW.id AND released_at IS NULL;
    RETURN NULL;
END
$body$;
"""

OUTCOMES = (
    "('evidence_collected', 'failed_retryable', 'failed_final', 'expired'{extra})"
)


def outcome_check(extra: str) -> str:
    return (
        "ALTER TABLE sentinel.task_leases ADD CONSTRAINT ck_task_lease_outcome CHECK ("
        "(released_at IS NULL) = (outcome IS NULL) AND (outcome IS NULL OR outcome IN "
        + OUTCOMES.format(extra=extra)
        + "))"
    )


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.task_leases DROP CONSTRAINT ck_task_lease_outcome")
    op.execute(outcome_check(", 'revoked'"))
    op.execute(FUNCTIONS)
    op.execute("REVOKE ALL ON FUNCTION sentinel.revoke_task_lease() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER task_lease_revoke AFTER UPDATE OF state ON sentinel.tasks
        FOR EACH ROW WHEN (OLD.state = 'running' AND NEW.state <> 'running')
        EXECUTE FUNCTION sentinel.revoke_task_lease()
    """)


def _earlier(name: str) -> ModuleType:
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_sentinel_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def downgrade() -> None:
    op.execute("DROP TRIGGER task_lease_revoke ON sentinel.tasks")
    op.execute("DROP FUNCTION sentinel.revoke_task_lease()")
    op.execute(
        "UPDATE sentinel.task_leases SET outcome = 'expired' WHERE outcome = 'revoked'"
    )
    op.execute("ALTER TABLE sentinel.task_leases DROP CONSTRAINT ck_task_lease_outcome")
    op.execute(outcome_check(""))
    leases = _earlier("0037_worker_leases").FUNCTIONS
    for name in ("heartbeat_lease", "leased_task", "finish_lease"):
        start = leases.index(f"CREATE FUNCTION sentinel.{name}(")
        end = leases.index("$body$;", start) + len("$body$;")
        op.execute(
            leases[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")
        )
    submit = _earlier("0038_task_results").SUBMIT
    op.execute(submit.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"))
