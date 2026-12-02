"""Idempotent task results and numbered attempts.

A worker submits a result through `submit_result`. The first submission for a lease
stores it and moves the task to evidence_collected; repeating the identical submission
(for example after a crash before the worker saw the commit) returns 'duplicate' and
changes nothing; a different payload for the same task is refused. Each lease records
its attempt number, so the lease table is the task's attempt history.
"""

from alembic import op

revision = "0038_task_results"
down_revision = "0037_worker_leases"
branch_labels = None
depends_on = None

WORKER = """
    SELECT id INTO worker FROM sentinel.workers
    WHERE login = session_user AND NOT disabled;
    IF worker IS NULL THEN
        RAISE EXCEPTION 'unregistered_worker' USING ERRCODE = '42501';
    END IF;
"""

SUBMIT = f"""
CREATE FUNCTION sentinel.submit_result(p_lease uuid, p_result jsonb, p_reason text)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    worker uuid;
    lease record;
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
    SELECT l.id, l.task_id, l.org_id, l.engagement_id, l.task_version, l.released_at,
           l.expires_at
    INTO lease
    FROM sentinel.task_leases AS l
    WHERE l.id = p_lease AND l.worker_id = worker
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    SELECT result_sha256 INTO stored FROM sentinel.task_results WHERE task_id = lease.task_id;
    IF stored IS NOT NULL THEN
        IF stored = digest THEN
            RETURN 'duplicate';
        END IF;
        RAISE EXCEPTION 'result_conflict' USING ERRCODE = '23505';
    END IF;
    IF lease.released_at IS NOT NULL OR lease.expires_at <= now() THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    UPDATE sentinel.tasks
    SET state = 'evidence_collected', state_reason = p_reason,
        version = lease.task_version + 1
    WHERE id = lease.task_id AND version = lease.task_version AND state = 'running';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_lost' USING ERRCODE = '55000';
    END IF;
    INSERT INTO sentinel.task_results
        (task_id, org_id, engagement_id, lease_id, result, result_sha256)
    VALUES (lease.task_id, lease.org_id, lease.engagement_id, lease.id, p_result, digest);
    UPDATE sentinel.task_leases SET released_at = now(), outcome = 'evidence_collected'
    WHERE id = lease.id;
    RETURN 'stored';
END
$body$
"""

NUMBER = """
CREATE FUNCTION sentinel.number_attempt() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    NEW.attempt := 1 + (SELECT count(*) FROM sentinel.task_leases WHERE task_id = NEW.task_id);
    RETURN NEW;
END
$body$
"""

APPEND_ONLY = """
CREATE FUNCTION sentinel.reject_result_change() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'task results are append-only' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.execute("ALTER TABLE sentinel.task_leases ADD COLUMN attempt integer")
    op.execute("""
        UPDATE sentinel.task_leases AS l SET attempt = numbered.n
        FROM (SELECT id, row_number() OVER (PARTITION BY task_id ORDER BY acquired_at, id) AS n
              FROM sentinel.task_leases) AS numbered
        WHERE numbered.id = l.id
    """)
    op.execute("ALTER TABLE sentinel.task_leases ALTER COLUMN attempt SET NOT NULL")
    op.execute(
        "ALTER TABLE sentinel.task_leases ADD CONSTRAINT uq_task_lease_attempt "
        "UNIQUE (task_id, attempt)"
    )
    op.execute(NUMBER)
    op.execute("""
        CREATE TRIGGER task_lease_attempt BEFORE INSERT ON sentinel.task_leases
        FOR EACH ROW EXECUTE FUNCTION sentinel.number_attempt()
    """)
    op.execute("""
        CREATE TABLE sentinel.task_results (
            task_id uuid PRIMARY KEY,
            org_id uuid NOT NULL,
            engagement_id uuid NOT NULL,
            lease_id uuid NOT NULL REFERENCES sentinel.task_leases (id),
            result jsonb NOT NULL,
            result_sha256 varchar(64) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT fk_task_result_task FOREIGN KEY (org_id, engagement_id, task_id)
                REFERENCES sentinel.tasks (org_id, engagement_id, id)
        )
    """)
    op.execute(APPEND_ONLY)
    op.execute("""
        CREATE TRIGGER task_results_append_only BEFORE UPDATE OR DELETE
        ON sentinel.task_results FOR EACH ROW
        EXECUTE FUNCTION sentinel.reject_result_change()
    """)
    op.execute("ALTER TABLE sentinel.task_results ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.task_results TO sentinel_runtime")
    op.execute("""
        CREATE POLICY read_task_results ON sentinel.task_results FOR SELECT
        TO sentinel_runtime
        USING (org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid)
    """)
    op.execute(SUBMIT)
    op.execute(
        "REVOKE ALL ON FUNCTION sentinel.submit_result(uuid, jsonb, text) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.submit_result(uuid, jsonb, text) "
        "TO sentinel_worker"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.submit_result(uuid, jsonb, text)")
    op.execute("DROP TABLE sentinel.task_results")
    op.execute("DROP FUNCTION sentinel.reject_result_change()")
    op.execute("DROP TRIGGER task_lease_attempt ON sentinel.task_leases")
    op.execute("DROP FUNCTION sentinel.number_attempt()")
    op.execute("ALTER TABLE sentinel.task_leases DROP CONSTRAINT uq_task_lease_attempt")
    op.execute("ALTER TABLE sentinel.task_leases DROP COLUMN attempt")
