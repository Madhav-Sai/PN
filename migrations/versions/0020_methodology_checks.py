"""Per-engagement methodology checks with enforced status rules."""

import sqlalchemy as sa
from alembic import op

revision = "0020_methodology_checks"
down_revision = "0019_import_attempts"
branch_labels = None
depends_on = None

STATUSES = ("pending", "pass", "fail", "partial", "blocked", "not_applicable")
VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = methodology_checks.org_id
          AND engagement.id = methodology_checks.engagement_id
    )
"""

GUARD = """
CREATE FUNCTION sentinel.protect_methodology_check() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'methodology checks cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.catalog_name, NEW.catalog_version,
           NEW.catalog_sha256, NEW.check_id, NEW.check_version, NEW.asset_id, NEW.service_id,
           NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.catalog_name, OLD.catalog_version,
           OLD.catalog_sha256, OLD.check_id, OLD.check_version, OLD.asset_id, OLD.service_id,
           OLD.created_at)
    THEN
        RAISE EXCEPTION 'methodology check identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'stale methodology check version' USING ERRCODE = '40001';
    END IF;
    NEW.decided_at := CASE WHEN NEW.status = 'pending' THEN NULL ELSE now() END;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "methodology_checks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_name", sa.String(64), nullable=False),
        sa.Column("catalog_version", sa.String(16), nullable=False),
        sa.Column("catalog_sha256", sa.String(64), nullable=False),
        sa.Column("check_id", sa.String(32), nullable=False),
        sa.Column("check_version", sa.String(16), nullable=False),
        sa.Column("asset_id", sa.Uuid()),
        sa.Column("service_id", sa.Uuid()),
        sa.Column("status", sa.String(14), nullable=False, server_default="pending"),
        sa.Column("rationale", sa.String(2000)),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "service_id"],
            [
                "sentinel.services.org_id",
                "sentinel.services.engagement_id",
                "sentinel.services.id",
            ],
        ),
        sa.UniqueConstraint(
            "engagement_id",
            "catalog_name",
            "check_id",
            "asset_id",
            "service_id",
            name="uq_methodology_check_target",
            postgresql_nulls_not_distinct=True,
        ),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_methodology_check_binding"
        ),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in STATUSES) + ")",
            name="ck_methodology_check_status",
        ),
        sa.CheckConstraint(
            "status NOT IN ('not_applicable', 'blocked') "
            "OR (rationale IS NOT NULL AND length(btrim(rationale)) >= 10)",
            name="ck_methodology_check_rationale",
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (decided_by IS NULL)",
            name="ck_methodology_check_decider",
        ),
        sa.CheckConstraint(
            "service_id IS NULL OR asset_id IS NOT NULL", name="ck_check_target"
        ),
        sa.CheckConstraint(
            "catalog_sha256 ~ '^[0-9a-f]{64}$'", name="ck_check_catalog_hash"
        ),
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER methodology_check_guard
        BEFORE UPDATE OR DELETE ON sentinel.methodology_checks
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_methodology_check()
    """)
    op.execute("ALTER TABLE sentinel.methodology_checks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.methodology_checks FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.methodology_checks TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, catalog_name, catalog_version, catalog_sha256,
                      check_id, check_version, asset_id, service_id)
        ON sentinel.methodology_checks TO sentinel_runtime
    """)
    op.execute(
        "GRANT UPDATE (status, rationale, decided_by, version) "
        "ON sentinel.methodology_checks TO sentinel_runtime"
    )
    actor = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
    op.execute(f"""
        CREATE POLICY read_methodology_checks ON sentinel.methodology_checks
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY add_methodology_checks ON sentinel.methodology_checks
        FOR INSERT TO sentinel_runtime WITH CHECK ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY decide_methodology_checks ON sentinel.methodology_checks
        FOR UPDATE TO sentinel_runtime
        USING ({VISIBLE})
        WITH CHECK ({VISIBLE} AND (decided_by IS NULL OR decided_by = {actor}))
    """)


def downgrade() -> None:
    op.drop_table("methodology_checks", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_methodology_check()")
