"""Persist immutable rules-of-engagement revisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_scope_revisions"
down_revision = "0005_engagement_drafts"
branch_labels = None
depends_on = None

LEAD_SCOPE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = scope_revisions.org_id
          AND engagement.id = scope_revisions.engagement_id
    )
"""


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_engagement_org_id", "engagements", ["org_id", "id"], schema="sentinel"
    )
    op.create_table(
        "scope_revisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("rules", JSONB(), nullable=False),
        sa.Column("rules_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="draft"),
        sa.Column("approved_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "revision", name="uq_scope_revision_number"
        ),
        sa.UniqueConstraint(
            "org_id",
            "engagement_id",
            "idempotency_key",
            name="uq_scope_revision_create_key",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_scope_revision_positive"),
        sa.CheckConstraint(
            "expires_at > starts_at", name="ck_scope_revision_time_window"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'revoked')",
            name="ck_scope_revision_status",
        ),
        sa.CheckConstraint(
            "(status = 'draft' AND approved_by IS NULL AND approved_at IS NULL) OR "
            "(status IN ('approved', 'revoked') AND approved_by IS NOT NULL AND approved_at IS NOT NULL)",
            name="ck_scope_revision_approval_metadata",
        ),
        schema="sentinel",
    )
    op.execute("""
        CREATE FUNCTION sentinel.protect_scope_revision() RETURNS trigger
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
    """)
    op.execute("""
        CREATE TRIGGER scope_revision_guard
        BEFORE UPDATE OR DELETE ON sentinel.scope_revisions
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_scope_revision()
    """)
    op.execute("ALTER TABLE sentinel.scope_revisions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.scope_revisions FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.scope_revisions TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (
            id, org_id, engagement_id, revision, rules, rules_hash, idempotency_key,
            created_by, starts_at, expires_at
        ) ON sentinel.scope_revisions TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_own_scope ON sentinel.scope_revisions FOR SELECT TO sentinel_runtime
        USING ({LEAD_SCOPE})
    """)
    op.execute(f"""
        CREATE POLICY create_own_scope ON sentinel.scope_revisions FOR INSERT TO sentinel_runtime
        WITH CHECK (
            status = 'draft'
            AND created_by = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
            AND {LEAD_SCOPE}
        )
    """)


def downgrade() -> None:
    op.drop_table("scope_revisions", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_scope_revision()")
    op.drop_constraint(
        "uq_engagement_org_id", "engagements", schema="sentinel", type_="unique"
    )
