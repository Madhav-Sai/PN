"""Let the engagement lead approve and revoke immutable scope revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0007_scope_authorization"
down_revision = "0006_scope_revisions"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
LEAD_SCOPE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = scope_revisions.org_id
          AND engagement.id = scope_revisions.engagement_id
    )
"""
DECISION_COLUMNS = "status, approved_by, approved_at, revoked_by, revoked_at"

PREVIOUS_METADATA = (
    "(status = 'draft' AND approved_by IS NULL AND approved_at IS NULL) OR "
    "(status IN ('approved', 'revoked') AND approved_by IS NOT NULL AND approved_at IS NOT NULL)"
)
METADATA = (
    "(status = 'draft' AND approved_by IS NULL AND approved_at IS NULL "
    "AND revoked_by IS NULL AND revoked_at IS NULL) OR "
    "(status = 'approved' AND approved_by IS NOT NULL AND approved_at IS NOT NULL "
    "AND revoked_by IS NULL AND revoked_at IS NULL) OR "
    "(status = 'revoked' AND approved_by IS NOT NULL AND approved_at IS NOT NULL "
    "AND revoked_by IS NOT NULL AND revoked_at IS NOT NULL)"
)

GUARD = """
CREATE OR REPLACE FUNCTION sentinel.protect_scope_revision() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'approved scope revisions cannot be deleted' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END IF;

    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.revision, NEW.rules, NEW.rules_hash,
           NEW.idempotency_key, NEW.created_by, NEW.created_at, NEW.starts_at, NEW.expires_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.revision, OLD.rules, OLD.rules_hash,
           OLD.idempotency_key, OLD.created_by, OLD.created_at, OLD.starts_at, OLD.expires_at)
    THEN
        RAISE EXCEPTION 'scope revision content is immutable' USING ERRCODE = '23514';
    END IF;

    IF NEW.status IS NOT DISTINCT FROM OLD.status THEN
        IF NEW IS DISTINCT FROM OLD THEN
            RAISE EXCEPTION 'scope revision decision is immutable' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status = 'draft' AND NEW.status = 'approved' THEN
        -- The database clock records the decision; callers cannot backdate approval.
        NEW.approved_at := now();
        IF NEW.approved_at >= NEW.expires_at THEN
            RAISE EXCEPTION 'expired scope revisions cannot be approved' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status = 'approved' AND NEW.status = 'revoked'
       AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
       AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at
    THEN
        NEW.revoked_at := now();
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'invalid scope revision transition' USING ERRCODE = '23514';
END
$body$
"""

PREVIOUS_GUARD = """
CREATE OR REPLACE FUNCTION sentinel.protect_scope_revision() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'approved scope revisions cannot be deleted' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END IF;

    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.revision, NEW.rules, NEW.rules_hash,
           NEW.idempotency_key, NEW.created_by, NEW.created_at, NEW.starts_at, NEW.expires_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.revision, OLD.rules, OLD.rules_hash,
           OLD.idempotency_key, OLD.created_by, OLD.created_at, OLD.starts_at, OLD.expires_at)
    THEN
        RAISE EXCEPTION 'scope revision content is immutable' USING ERRCODE = '23514';
    END IF;

    IF (OLD.status = 'draft' AND NEW.status = 'revoked')
       OR (OLD.status = 'approved' AND (
           NEW.status = 'draft' OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
           OR NEW.approved_at IS DISTINCT FROM OLD.approved_at))
       OR (OLD.status = 'revoked' AND NEW IS DISTINCT FROM OLD)
    THEN
        RAISE EXCEPTION 'invalid scope revision transition' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.add_column(
        "scope_revisions",
        sa.Column("revoked_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        schema="sentinel",
    )
    op.add_column(
        "scope_revisions",
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        schema="sentinel",
    )
    op.drop_constraint(
        "ck_scope_revision_approval_metadata",
        "scope_revisions",
        schema="sentinel",
        type_="check",
    )
    op.create_check_constraint(
        "ck_scope_revision_approval_metadata",
        "scope_revisions",
        METADATA,
        schema="sentinel",
    )
    op.execute(GUARD)

    op.execute(
        f"GRANT UPDATE ({DECISION_COLUMNS}) ON sentinel.scope_revisions TO sentinel_runtime"
    )
    # Only the engagement lead sees the revision, and every decision names the acting lead.
    op.execute(f"""
        CREATE POLICY decide_own_scope ON sentinel.scope_revisions FOR UPDATE TO sentinel_runtime
        USING ({LEAD_SCOPE})
        WITH CHECK (
            {LEAD_SCOPE}
            AND (
                (status = 'approved' AND approved_by = {ACTOR})
                OR (status = 'revoked' AND revoked_by = {ACTOR})
            )
        )
    """)


def downgrade() -> None:
    op.execute("DROP POLICY decide_own_scope ON sentinel.scope_revisions")
    op.execute(
        f"REVOKE UPDATE ({DECISION_COLUMNS}) ON sentinel.scope_revisions FROM sentinel_runtime"
    )
    op.execute(PREVIOUS_GUARD)
    op.drop_constraint(
        "ck_scope_revision_approval_metadata",
        "scope_revisions",
        schema="sentinel",
        type_="check",
    )
    op.create_check_constraint(
        "ck_scope_revision_approval_metadata",
        "scope_revisions",
        PREVIOUS_METADATA,
        schema="sentinel",
    )
    op.drop_column("scope_revisions", "revoked_at", schema="sentinel")
    op.drop_column("scope_revisions", "revoked_by", schema="sentinel")
