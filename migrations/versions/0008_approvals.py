"""Bind one-time action approvals to an exact input, scope revision and expiry."""

import sqlalchemy as sa
from alembic import op

revision = "0008_approvals"
down_revision = "0007_scope_authorization"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
DECIDER = f"""
    EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = approvals.org_id AND membership.user_id = {ACTOR}
          AND membership.role IN ('lead', 'reviewer')
    )
"""
METADATA = (
    "(status = 'pending' AND decided_by IS NULL AND decided_at IS NULL "
    "AND reason IS NULL AND consumed_at IS NULL) OR "
    "(status IN ('granted', 'rejected') AND decided_by IS NOT NULL "
    "AND decided_at IS NOT NULL AND reason IS NOT NULL AND consumed_at IS NULL) OR "
    "(status = 'consumed' AND decided_by IS NOT NULL AND decided_at IS NOT NULL "
    "AND reason IS NOT NULL AND consumed_at IS NOT NULL)"
)

GUARD = """
CREATE FUNCTION sentinel.protect_approval() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'approvals cannot be deleted' USING ERRCODE = '23514';
    END IF;

    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.scope_revision_id, NEW.action,
           NEW.input_hash, NEW.input_summary, NEW.requested_by, NEW.requested_at,
           NEW.expires_at, NEW.idempotency_key)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.scope_revision_id, OLD.action,
           OLD.input_hash, OLD.input_summary, OLD.requested_by, OLD.requested_at,
           OLD.expires_at, OLD.idempotency_key)
    THEN
        RAISE EXCEPTION 'approval binding is immutable' USING ERRCODE = '23514';
    END IF;

    IF OLD.status = 'pending' AND NEW.status IN ('granted', 'rejected') THEN
        IF NEW.decided_by IS NULL OR NEW.decided_by = OLD.requested_by THEN
            RAISE EXCEPTION 'a requester cannot decide their own approval' USING ERRCODE = '23514';
        END IF;
        NEW.decided_at := now();
        IF NEW.status = 'granted' AND NEW.decided_at >= NEW.expires_at THEN
            RAISE EXCEPTION 'expired approvals cannot be granted' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status = 'granted' AND NEW.status = 'consumed'
       AND NEW.decided_by IS NOT DISTINCT FROM OLD.decided_by
       AND NEW.decided_at IS NOT DISTINCT FROM OLD.decided_at
       AND NEW.reason IS NOT DISTINCT FROM OLD.reason
    THEN
        NEW.consumed_at := now();
        IF NEW.consumed_at >= NEW.expires_at THEN
            RAISE EXCEPTION 'expired approvals cannot be used' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'invalid approval transition' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_scope_revision_binding",
        "scope_revisions",
        ["org_id", "engagement_id", "id"],
        schema="sentinel",
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("scope_revision_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("input_summary", sa.String(1200), nullable=False),
        sa.Column(
            "requested_by",
            sa.Uuid(),
            sa.ForeignKey("sentinel.users.id"),
            nullable=False,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.String(1000)),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "scope_revision_id"],
            [
                "sentinel.scope_revisions.org_id",
                "sentinel.scope_revisions.engagement_id",
                "sentinel.scope_revisions.id",
            ],
        ),
        sa.UniqueConstraint(
            "org_id",
            "requested_by",
            "idempotency_key",
            name="uq_approval_request_key",
        ),
        sa.CheckConstraint(
            "input_hash ~ '^[0-9a-f]{64}$'", name="ck_approval_input_hash"
        ),
        sa.CheckConstraint("btrim(input_summary) <> ''", name="ck_approval_summary"),
        sa.CheckConstraint(
            "expires_at > requested_at AND expires_at <= requested_at + interval '7 days'",
            name="ck_approval_expiry_window",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'granted', 'rejected', 'consumed')",
            name="ck_approval_status",
        ),
        sa.CheckConstraint(
            "reason IS NULL OR btrim(reason) <> ''", name="ck_approval_reason_present"
        ),
        sa.CheckConstraint(
            "decided_by IS NULL OR decided_by <> requested_by",
            name="ck_approval_separate_decider",
        ),
        sa.CheckConstraint(METADATA, name="ck_approval_decision_metadata"),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_approvals_engagement_status",
        "approvals",
        ["org_id", "engagement_id", "status"],
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER approval_guard
        BEFORE UPDATE OR DELETE ON sentinel.approvals
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_approval()
    """)
    op.execute("ALTER TABLE sentinel.approvals ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.approvals FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.approvals TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (
            id, org_id, engagement_id, scope_revision_id, action, input_hash,
            input_summary, requested_by, expires_at, idempotency_key
        ) ON sentinel.approvals TO sentinel_runtime
    """)
    op.execute(
        "GRANT UPDATE (status, decided_by, decided_at, reason, consumed_at) "
        "ON sentinel.approvals TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_approval ON sentinel.approvals FOR SELECT TO sentinel_runtime
        USING (org_id = {TENANT} AND (requested_by = {ACTOR} OR {DECIDER}))
    """)
    # A request must name the requester and bind the currently approved scope revision.
    op.execute(f"""
        CREATE POLICY request_approval ON sentinel.approvals FOR INSERT TO sentinel_runtime
        WITH CHECK (
            org_id = {TENANT}
            AND requested_by = {ACTOR}
            AND status = 'pending'
            AND EXISTS (
                SELECT 1 FROM sentinel.scope_revisions AS scope
                WHERE scope.org_id = approvals.org_id
                  AND scope.engagement_id = approvals.engagement_id
                  AND scope.id = approvals.scope_revision_id
                  AND scope.status = 'approved'
            )
        )
    """)
    op.execute(f"""
        CREATE POLICY decide_approval ON sentinel.approvals FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND status = 'pending' AND requested_by <> {ACTOR} AND {DECIDER})
        WITH CHECK (
            org_id = {TENANT} AND status IN ('granted', 'rejected') AND decided_by = {ACTOR}
        )
    """)
    op.execute(f"""
        CREATE POLICY consume_approval ON sentinel.approvals FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND status = 'granted' AND requested_by = {ACTOR})
        WITH CHECK (org_id = {TENANT} AND status = 'consumed' AND requested_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("approvals", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_approval()")
    op.drop_constraint(
        "uq_scope_revision_binding",
        "scope_revisions",
        schema="sentinel",
        type_="unique",
    )
