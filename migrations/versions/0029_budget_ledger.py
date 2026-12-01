"""Per-organization monthly model budget with atomic reservations."""

import sqlalchemy as sa
from alembic import op

revision = "0029_budget_ledger"
down_revision = "0028_check_evidence"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"

GUARD = """
CREATE FUNCTION sentinel.protect_reservation() RETURNS trigger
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
    NEW.settled_at := now();
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "org_budgets",
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            primary_key=True,
        ),
        sa.Column(
            "monthly_limit_inr", sa.Numeric(12, 2), nullable=False, server_default="0"
        ),
        sa.CheckConstraint("monthly_limit_inr >= 0", name="ck_budget_limit"),
        schema="sentinel",
    )
    op.create_table(
        "budget_reservations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.organizations.id"),
            nullable=False,
        ),
        sa.Column("engagement_id", sa.Uuid()),
        sa.Column("amount_inr", sa.Numeric(12, 4), nullable=False),
        sa.Column("purpose", sa.String(64), nullable=False),
        sa.Column("state", sa.String(9), nullable=False, server_default="reserved"),
        sa.Column("actual_inr", sa.Numeric(12, 4)),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("amount_inr > 0", name="ck_reservation_amount"),
        sa.CheckConstraint(
            "state IN ('reserved', 'committed', 'released')",
            name="ck_reservation_state",
        ),
        sa.CheckConstraint(
            "actual_inr IS NULL OR actual_inr >= 0", name="ck_reservation_actual"
        ),
        sa.CheckConstraint(
            "expires_at > created_at AND expires_at <= created_at + interval '1 hour'",
            name="ck_reservation_window",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_budget_reservations_period",
        "budget_reservations",
        ["org_id", "created_at"],
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER reservation_guard BEFORE UPDATE OR DELETE ON sentinel.budget_reservations
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_reservation()
    """)
    for table in ("org_budgets", "budget_reservations"):
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON sentinel.{table} TO sentinel_runtime")
        op.execute(f"""
            CREATE POLICY read_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING (org_id = {TENANT})
        """)
    # Limits are operator configuration; the API role can only reserve and settle.
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, amount_inr, purpose, created_by, expires_at)
        ON sentinel.budget_reservations TO sentinel_runtime
    """)
    op.execute(
        "GRANT UPDATE (state, actual_inr, settled_at) ON sentinel.budget_reservations "
        "TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY add_budget_reservations ON sentinel.budget_reservations
        FOR INSERT TO sentinel_runtime
        WITH CHECK (org_id = {TENANT} AND created_by = {ACTOR} AND state = 'reserved')
    """)
    op.execute(f"""
        CREATE POLICY settle_budget_reservations ON sentinel.budget_reservations
        FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND created_by = {ACTOR})
        WITH CHECK (org_id = {TENANT} AND created_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("budget_reservations", schema="sentinel")
    op.drop_table("org_budgets", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_reservation()")
