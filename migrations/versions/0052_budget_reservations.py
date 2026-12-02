"""Review 5 fixes for the budget ledger (M4-07).

* Reservations are made only through `sentinel.reserve_budget`, a definer function that
  takes the per-organization lock and checks the limit. The API role can no longer
  insert reservation rows directly (a direct insert could ignore the limit).
* A reservation cannot be committed after it expires: an expired reservation no longer
  counts as reserved, so committing it later could take the organization over its
  limit. The caller releases it instead.
* Live reservations count whatever month they were made in, so the month boundary
  does not double the money in flight.
"""

from alembic import op

revision = "0052_budget_reservations"
down_revision = "0051_planner_redispatch"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"

RESERVE = """
CREATE FUNCTION sentinel.reserve_budget(
    p_amount numeric, p_purpose text, p_engagement uuid, p_lifetime_seconds integer
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
DECLARE
    org uuid := NULLIF(current_setting('sentinel.org_id', true), '')::uuid;
    actor uuid := NULLIF(current_setting('sentinel.user_id', true), '')::uuid;
    budget numeric;
    committed numeric;
    reserved numeric;
    created uuid;
BEGIN
    IF org IS NULL OR actor IS NULL OR NOT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        JOIN sentinel.organizations AS o ON o.id = m.org_id
        WHERE m.org_id = org AND m.user_id = actor AND o.status = 'active'
    ) THEN
        RAISE EXCEPTION 'not_a_member' USING ERRCODE = '42501';
    END IF;
    IF p_amount IS NULL OR p_amount <= 0 THEN
        RAISE EXCEPTION 'invalid_amount' USING ERRCODE = '22023';
    END IF;
    IF p_lifetime_seconds IS NULL OR p_lifetime_seconds NOT BETWEEN 1 AND 3600 THEN
        RAISE EXCEPTION 'invalid_lifetime' USING ERRCODE = '22023';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('sentinel.budget:' || org, 0));
    SELECT b.monthly_limit_inr INTO budget FROM sentinel.org_budgets AS b
    WHERE b.org_id = org;
    SELECT
        coalesce(sum(r.actual_inr) FILTER (
            WHERE r.state = 'committed'
              AND r.created_at >= date_trunc('month', now())), 0),
        coalesce(sum(r.amount_inr) FILTER (
            WHERE r.state = 'reserved' AND r.expires_at > clock_timestamp()), 0)
    INTO committed, reserved
    FROM sentinel.budget_reservations AS r WHERE r.org_id = org;
    IF p_amount > coalesce(budget, 0) - committed - reserved THEN
        RAISE EXCEPTION 'budget_exhausted' USING ERRCODE = '53400';
    END IF;
    INSERT INTO sentinel.budget_reservations
        (id, org_id, engagement_id, amount_inr, purpose, created_by, expires_at)
    VALUES
        (gen_random_uuid(), org, p_engagement, p_amount, left(p_purpose, 64), actor,
         now() + make_interval(secs => p_lifetime_seconds))
    RETURNING id INTO created;
    RETURN created;
END
$body$
"""

GUARD = """
CREATE OR REPLACE FUNCTION sentinel.protect_reservation() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'budget reservations cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.amount_inr, NEW.purpose, NEW.created_by,
           NEW.created_at, NEW.expires_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.amount_inr, OLD.purpose,
                            OLD.created_by, OLD.created_at, OLD.expires_at)
    THEN
        RAISE EXCEPTION 'reservation terms are immutable' USING ERRCODE = '23514';
    END IF;
    IF OLD.state <> 'reserved' OR NEW.state NOT IN ('committed', 'released') THEN
        RAISE EXCEPTION 'invalid reservation transition' USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'committed' AND (NEW.actual_inr IS NULL OR NEW.actual_inr > OLD.amount_inr) THEN
        RAISE EXCEPTION 'actual cost must be recorded and within the reservation'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'committed' AND clock_timestamp() > OLD.expires_at THEN
        RAISE EXCEPTION 'reservation_expired' USING ERRCODE = '23514';
    END IF;
    NEW.settled_at := now();
    RETURN NEW;
END
$body$
"""

PREVIOUS_GUARD = GUARD.replace(
    """    IF NEW.state = 'committed' AND clock_timestamp() > OLD.expires_at THEN
        RAISE EXCEPTION 'reservation_expired' USING ERRCODE = '23514';
    END IF;
""",
    "",
)


def upgrade() -> None:
    op.execute(GUARD)
    op.execute(RESERVE)
    signature = "sentinel.reserve_budget(numeric, text, uuid, integer)"
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO sentinel_runtime")
    op.execute("DROP POLICY add_budget_reservations ON sentinel.budget_reservations")
    op.execute("REVOKE INSERT ON sentinel.budget_reservations FROM sentinel_runtime")
    # The definer runs as the owner; both tables force row security.
    for table in ("org_budgets", "budget_reservations"):
        op.execute(
            f"CREATE POLICY reserve_budget_{table} ON sentinel.{table} "
            "FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true)"
        )


def downgrade() -> None:
    for table in ("org_budgets", "budget_reservations"):
        op.execute(f"DROP POLICY reserve_budget_{table} ON sentinel.{table}")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, amount_inr, purpose, created_by, expires_at)
        ON sentinel.budget_reservations TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY add_budget_reservations ON sentinel.budget_reservations
        FOR INSERT TO sentinel_runtime
        WITH CHECK (org_id = {TENANT} AND created_by = {ACTOR} AND state = 'reserved')
    """)
    op.execute("DROP FUNCTION sentinel.reserve_budget(numeric, text, uuid, integer)")
    op.execute(PREVIOUS_GUARD)
