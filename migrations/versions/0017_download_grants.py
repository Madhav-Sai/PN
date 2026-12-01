"""Short-lived, single-use, user-bound artifact download grants."""

import sqlalchemy as sa
from alembic import op

revision = "0017_download_grants"
down_revision = "0016_redaction_reports"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

GUARD = """
CREATE FUNCTION sentinel.protect_download_grant() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'download grants cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.token_hash, NEW.org_id, NEW.engagement_id, NEW.artifact_id, NEW.user_id,
           NEW.created_at, NEW.expires_at)
       IS DISTINCT FROM
       ROW(OLD.token_hash, OLD.org_id, OLD.engagement_id, OLD.artifact_id, OLD.user_id,
           OLD.created_at, OLD.expires_at)
       OR OLD.used_at IS NOT NULL OR NEW.used_at IS NULL
    THEN
        RAISE EXCEPTION 'a download grant is used at most once' USING ERRCODE = '23514';
    END IF;
    NEW.used_at := now();
    IF NEW.used_at >= NEW.expires_at THEN
        RAISE EXCEPTION 'download grant expired' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "download_grants",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.CheckConstraint(
            "token_hash ~ '^[0-9a-f]{64}$'", name="ck_download_token_hash"
        ),
        sa.CheckConstraint(
            "expires_at > created_at AND expires_at <= created_at + interval '15 minutes'",
            name="ck_download_grant_lifetime",
        ),
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER download_grant_guard BEFORE UPDATE OR DELETE ON sentinel.download_grants
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_download_grant()
    """)
    op.execute("ALTER TABLE sentinel.download_grants ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.download_grants FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.download_grants TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (token_hash, org_id, engagement_id, artifact_id, user_id, expires_at)
        ON sentinel.download_grants TO sentinel_runtime
    """)
    op.execute("GRANT UPDATE (used_at) ON sentinel.download_grants TO sentinel_runtime")
    own = f"org_id = {TENANT} AND user_id = {ACTOR}"
    op.execute(f"""
        CREATE POLICY own_download_grants ON sentinel.download_grants
        FOR SELECT TO sentinel_runtime USING ({own})
    """)
    op.execute(f"""
        CREATE POLICY create_download_grants ON sentinel.download_grants
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {own} AND EXISTS (
                SELECT 1 FROM sentinel.artifacts AS artifact
                WHERE artifact.id = download_grants.artifact_id
            )
        )
    """)
    op.execute(f"""
        CREATE POLICY use_download_grants ON sentinel.download_grants
        FOR UPDATE TO sentinel_runtime USING ({own}) WITH CHECK ({own})
    """)


def downgrade() -> None:
    op.drop_table("download_grants", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_download_grant()")
