"""Evidence for a leased task, for analysis workers.

Workers never read tenant tables. `sentinel.leased_evidence(lease)` returns the stored
observations that the leased task's input references (its `asset_id` / `asset_ids`,
narrowed to its `service_id` when given), from the task's own engagement only, at most
200 rows. It first calls `leased_task(lease)`, so the same checks apply: registered
worker, live unexpired lease on a running task at the lease's version, and no global,
engagement or scope stop.
"""

from alembic import op

revision = "0044_worker_evidence"
down_revision = "0043_review_fixes"
branch_labels = None
depends_on = None

MAX_ROWS = 200

EVIDENCE = f"""
CREATE FUNCTION sentinel.leased_evidence(p_lease uuid)
RETURNS TABLE (
    observation_id uuid, asset_id uuid, asset text, protocol text, port integer,
    state text, service jsonb, observed_at timestamptz, locator text
)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    task record;
    wanted uuid[];
    narrowed uuid;
BEGIN
    -- Raises unless the caller's lease is live and not halted.
    SELECT * INTO task FROM sentinel.leased_task(p_lease);
    wanted := ARRAY(
        SELECT v::uuid FROM (
            SELECT task.input ->> 'asset_id' AS v
            UNION
            SELECT jsonb_array_elements_text(
                CASE WHEN jsonb_typeof(task.input -> 'asset_ids') = 'array'
                     THEN task.input -> 'asset_ids' ELSE '[]'::jsonb END
            )
        ) AS ids
        WHERE v IS NOT NULL AND pg_input_is_valid(v, 'uuid')
    );
    IF pg_input_is_valid(coalesce(task.input ->> 'service_id', ''), 'uuid') THEN
        narrowed := (task.input ->> 'service_id')::uuid;
    END IF;
    RETURN QUERY
    SELECT o.id, o.asset_id, a.canonical_identifier::text, o.protocol::text, o.port,
           o.state::text, o.service, o.observed_at, o.locator::text
    FROM sentinel.observations AS o
    JOIN sentinel.assets AS a
      ON a.org_id = o.org_id AND a.engagement_id = o.engagement_id AND a.id = o.asset_id
    WHERE o.org_id = task.org_id AND o.engagement_id = task.engagement_id
      AND o.asset_id = ANY (wanted)
      AND (narrowed IS NULL OR o.service_id = narrowed)
    ORDER BY o.observed_at DESC NULLS LAST, o.id
    LIMIT {MAX_ROWS};
END
$body$
"""

SIGNATURE = "sentinel.leased_evidence(uuid)"


def upgrade() -> None:
    op.execute(EVIDENCE)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO sentinel_worker")
    # The definer reads observations, which force row security.
    op.execute(
        "CREATE POLICY worker_evidence_observations ON sentinel.observations "
        "FOR SELECT TO CURRENT_USER USING (true)"
    )


def downgrade() -> None:
    op.execute("DROP POLICY worker_evidence_observations ON sentinel.observations")
    op.execute(f"DROP FUNCTION {SIGNATURE}")
