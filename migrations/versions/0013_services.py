"""Services per asset endpoint and evidence-backed asset relationships."""

import sqlalchemy as sa
from alembic import op

revision = "0013_services"
down_revision = "0012_inventory"
branch_labels = None
depends_on = None


def visible(table: str) -> str:
    return f"""
        org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
        AND EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {table}.org_id AND engagement.id = {table}.engagement_id
        )
    """


SERVICE_GUARD = """
CREATE FUNCTION sentinel.protect_service() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'services are removed only by retention jobs' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.asset_id, NEW.protocol, NEW.port,
           NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.asset_id, OLD.protocol, OLD.port,
           OLD.created_at)
    THEN
        RAISE EXCEPTION 'service identity is immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "services",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("protocol", sa.String(4), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("current_observation_id", sa.Uuid()),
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
        sa.UniqueConstraint(
            "org_id",
            "engagement_id",
            "asset_id",
            "protocol",
            "port",
            name="uq_service_endpoint",
        ),
        sa.UniqueConstraint("org_id", "engagement_id", "id", name="uq_service_binding"),
        sa.CheckConstraint("port BETWEEN 0 AND 65535", name="ck_service_port"),
        sa.CheckConstraint(
            "protocol IN ('tcp', 'udp', 'sctp', 'ip')", name="ck_service_protocol"
        ),
        schema="sentinel",
    )
    op.add_column("observations", sa.Column("service_id", sa.Uuid()), schema="sentinel")
    op.create_foreign_key(
        "fk_observation_service",
        "observations",
        "services",
        ["org_id", "engagement_id", "service_id"],
        ["org_id", "engagement_id", "id"],
        source_schema="sentinel",
        referent_schema="sentinel",
    )
    op.create_foreign_key(
        "fk_service_current_observation",
        "services",
        "observations",
        ["current_observation_id"],
        ["id"],
        source_schema="sentinel",
        referent_schema="sentinel",
    )
    op.create_table(
        "relationships",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("from_asset_id", sa.Uuid(), nullable=False),
        sa.Column("to_asset_id", sa.Uuid(), nullable=False),
        sa.Column("relationship_type", sa.String(16), nullable=False),
        sa.Column("evidence", sa.String(253), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("confidence", sa.String(6), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "from_asset_id"],
            [
                "sentinel.assets.org_id",
                "sentinel.assets.engagement_id",
                "sentinel.assets.id",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "to_asset_id"],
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
            "from_asset_id",
            "to_asset_id",
            "relationship_type",
            "evidence",
            name="uq_relationship",
        ),
        sa.CheckConstraint("from_asset_id < to_asset_id", name="ck_relationship_order"),
        sa.CheckConstraint(
            "relationship_type IN ('shared_mac', 'shared_hostname')",
            name="ck_relationship_type",
        ),
        sa.CheckConstraint(
            "confidence IN ('low', 'medium', 'high')", name="ck_relationship_confidence"
        ),
        schema="sentinel",
    )
    op.execute(SERVICE_GUARD)
    op.execute("""
        CREATE TRIGGER service_guard BEFORE UPDATE OR DELETE ON sentinel.services
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_service()
    """)
    op.execute("""
        CREATE TRIGGER relationships_append_only BEFORE UPDATE OR DELETE ON sentinel.relationships
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    for table in ("services", "relationships"):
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
        "GRANT UPDATE (current_observation_id) ON sentinel.services TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY current_services ON sentinel.services FOR UPDATE TO sentinel_runtime
        USING ({visible("services")}) WITH CHECK ({visible("services")})
    """)


def downgrade() -> None:
    op.drop_table("relationships", schema="sentinel")
    op.drop_constraint(
        "fk_service_current_observation",
        "services",
        schema="sentinel",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_observation_service", "observations", schema="sentinel", type_="foreignkey"
    )
    op.drop_column("observations", "service_id", schema="sentinel")
    op.drop_table("services", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_service()")
