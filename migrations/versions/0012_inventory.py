"""Stable per-engagement assets, evidence-backed aliases and immutable observations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012_inventory"
down_revision = "0011_artifacts"
branch_labels = None
depends_on = None

TABLES = ("assets", "asset_aliases", "observations")


def visible(table: str) -> str:
    return f"""
        org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
        AND EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {table}.org_id AND engagement.id = {table}.engagement_id
        )
    """


ASSET_GUARD = """
CREATE FUNCTION sentinel.protect_asset() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'assets are removed only by retention jobs' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.asset_type, NEW.canonical_identifier,
           NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.asset_type, OLD.canonical_identifier,
           OLD.created_at)
    THEN
        RAISE EXCEPTION 'asset identity is immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

APPEND_ONLY = """
CREATE FUNCTION sentinel.reject_inventory_change() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'imported evidence records are immutable' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("asset_type", sa.String(2), nullable=False),
        sa.Column("canonical_identifier", sa.String(64), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True)),
        sa.Column("last_seen", sa.DateTime(timezone=True)),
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
        sa.UniqueConstraint(
            "org_id",
            "engagement_id",
            "asset_type",
            "canonical_identifier",
            name="uq_asset_identity",
        ),
        sa.UniqueConstraint("org_id", "engagement_id", "id", name="uq_asset_binding"),
        sa.CheckConstraint("asset_type IN ('ip')", name="ck_asset_type"),
        sa.CheckConstraint(
            "first_seen IS NULL OR last_seen IS NULL OR first_seen <= last_seen",
            name="ck_asset_seen_order",
        ),
        schema="sentinel",
    )
    op.create_table(
        "observations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("source_observation_id", sa.String(128), nullable=False),
        sa.Column("parser", sa.String(64), nullable=False),
        sa.Column("parser_version", sa.String(32), nullable=False),
        sa.Column("protocol", sa.String(4), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(64)),
        sa.Column("service", JSONB()),
        sa.Column("attributes", JSONB()),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("locator", sa.String(256), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        sa.UniqueConstraint(
            "org_id",
            "engagement_id",
            "artifact_id",
            "source_observation_id",
            name="uq_observation_source",
        ),
        sa.CheckConstraint("port BETWEEN 0 AND 65535", name="ck_observation_port"),
        sa.CheckConstraint(
            "protocol IN ('tcp', 'udp', 'sctp', 'ip')", name="ck_observation_protocol"
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_observations_asset",
        "observations",
        ["org_id", "engagement_id", "asset_id", "observed_at"],
        schema="sentinel",
    )
    op.create_table(
        "asset_aliases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("alias_type", sa.String(8), nullable=False),
        sa.Column("alias", sa.String(253), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("locator", sa.String(256), nullable=False),
        sa.Column("confidence", sa.String(6), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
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
            ["org_id", "engagement_id", "artifact_id"],
            [
                "sentinel.artifacts.org_id",
                "sentinel.artifacts.engagement_id",
                "sentinel.artifacts.id",
            ],
        ),
        sa.UniqueConstraint(
            "asset_id",
            "alias_type",
            "alias",
            "artifact_id",
            name="uq_asset_alias_source",
        ),
        sa.CheckConstraint("alias_type IN ('hostname', 'mac')", name="ck_alias_type"),
        sa.CheckConstraint(
            "confidence IN ('low', 'medium', 'high')", name="ck_alias_confidence"
        ),
        schema="sentinel",
    )
    op.execute(ASSET_GUARD)
    op.execute(APPEND_ONLY)
    op.execute("""
        CREATE TRIGGER asset_guard BEFORE UPDATE OR DELETE ON sentinel.assets
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_asset()
    """)
    for table in ("observations", "asset_aliases"):
        op.execute(f"""
            CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON sentinel.{table}
            FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
        """)
    for table in TABLES:
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT, INSERT ON sentinel.{table} TO sentinel_runtime")
        op.execute(f"""
            CREATE POLICY read_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING ({visible(table)})
        """)
        op.execute(f"""
            CREATE POLICY add_{table} ON sentinel.{table} FOR INSERT TO sentinel_runtime
            WITH CHECK ({visible(table)})
        """)
    op.execute(
        "GRANT UPDATE (first_seen, last_seen) ON sentinel.assets TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY seen_assets ON sentinel.assets FOR UPDATE TO sentinel_runtime
        USING ({visible("assets")}) WITH CHECK ({visible("assets")})
    """)


def downgrade() -> None:
    op.drop_table("asset_aliases", schema="sentinel")
    op.drop_table("observations", schema="sentinel")
    op.drop_table("assets", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.reject_inventory_change()")
    op.execute("DROP FUNCTION sentinel.protect_asset()")
