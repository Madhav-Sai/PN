"""Tenant-scoped metadata for immutable evidence artifacts in private object storage."""

import sqlalchemy as sa
from alembic import op

revision = "0011_artifacts"
down_revision = "0010_stop_controls"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = artifacts.org_id AND engagement.id = artifacts.engagement_id
    )
"""

GUARD = """
CREATE FUNCTION sentinel.protect_artifact() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'artifacts are removed only by retention jobs' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.sha256, NEW.size_bytes, NEW.media_type,
           NEW.object_key, NEW.classification, NEW.source, NEW.display_name,
           NEW.received_at, NEW.created_by)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.sha256, OLD.size_bytes, OLD.media_type,
           OLD.object_key, OLD.classification, OLD.source, OLD.display_name,
           OLD.received_at, OLD.created_by)
    THEN
        RAISE EXCEPTION 'artifact metadata is immutable' USING ERRCODE = '23514';
    END IF;
    IF OLD.state = 'quarantined' AND NEW.state IN ('accepted', 'rejected') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'invalid artifact state transition' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "artifacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.String(127), nullable=False),
        sa.Column("object_key", sa.String(101), nullable=False),
        sa.Column("classification", sa.String(12), nullable=False),
        sa.Column("source", sa.String(7), nullable=False),
        sa.Column("display_name", sa.String(255)),
        sa.Column("state", sa.String(11), nullable=False, server_default="quarantined"),
        sa.Column("state_reason", sa.String(500)),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        sa.UniqueConstraint("object_key", name="uq_artifact_object_key"),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_artifact_binding"
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="ck_artifact_sha256"),
        sa.CheckConstraint("size_bytes >= 0", name="ck_artifact_size"),
        sa.CheckConstraint(
            "media_type ~ '^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$'",
            name="ck_artifact_media_type",
        ),
        sa.CheckConstraint(
            "object_key = org_id::text || '/' || substring(object_key from 38) "
            "AND object_key ~ '/[0-9a-f]{64}$'",
            name="ck_artifact_object_key",
        ),
        sa.CheckConstraint(
            "classification IN ('public', 'internal', 'confidential', 'restricted')",
            name="ck_artifact_classification",
        ),
        sa.CheckConstraint(
            "source IN ('upload', 'fixture', 'manual', 'derived')",
            name="ck_artifact_source",
        ),
        sa.CheckConstraint(
            "state IN ('quarantined', 'accepted', 'rejected')", name="ck_artifact_state"
        ),
        sa.CheckConstraint(
            "(state = 'rejected') = (state_reason IS NOT NULL)",
            name="ck_artifact_state_reason",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_artifacts_engagement",
        "artifacts",
        ["org_id", "engagement_id", "state"],
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_artifacts_sha256",
        "artifacts",
        ["org_id", "sha256"],
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER artifact_guard BEFORE UPDATE OR DELETE ON sentinel.artifacts
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_artifact()
    """)
    op.execute("ALTER TABLE sentinel.artifacts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.artifacts FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.artifacts TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (
            id, org_id, engagement_id, sha256, size_bytes, media_type, object_key,
            classification, source, display_name, created_by
        ) ON sentinel.artifacts TO sentinel_runtime
    """)
    op.execute(
        "GRANT UPDATE (state, state_reason) ON sentinel.artifacts TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_artifact ON sentinel.artifacts FOR SELECT TO sentinel_runtime
        USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY add_artifact ON sentinel.artifacts FOR INSERT TO sentinel_runtime
        WITH CHECK ({VISIBLE} AND created_by = {ACTOR} AND state = 'quarantined')
    """)
    op.execute(f"""
        CREATE POLICY review_artifact ON sentinel.artifacts FOR UPDATE TO sentinel_runtime
        USING ({VISIBLE}) WITH CHECK ({VISIBLE})
    """)


def downgrade() -> None:
    op.drop_table("artifacts", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_artifact()")
