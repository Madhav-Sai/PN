"""Advisory matches on findings. Version-only matches can never support confirmation."""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0022_advisory_matches"
down_revision = "0021_findings"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = advisory_matches.org_id
          AND engagement.id = advisory_matches.engagement_id
    )
"""
ADVISORY_RULE = """
        IF EXISTS (SELECT 1 FROM sentinel.advisory_matches AS m WHERE m.finding_id = NEW.id)
           AND NOT EXISTS (
               SELECT 1 FROM sentinel.advisory_matches AS m
               WHERE m.finding_id = NEW.id AND m.basis = 'configuration'
           )
        THEN
            RAISE EXCEPTION 'an advisory finding needs more than a version match to be confirmed'
                USING ERRCODE = '23514';
        END IF;
        NEW.reviewed_at := now();"""


def _guard() -> str:
    path = Path(__file__).with_name("0021_findings.py")
    spec = importlib.util.spec_from_file_location("findings_0021", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module.GUARD)


def upgrade() -> None:
    op.create_table(
        "advisory_matches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("advisory_id", sa.String(24), nullable=False),
        sa.Column("advisory_version", sa.String(16), nullable=False),
        sa.Column("basis", sa.String(16), nullable=False),
        sa.Column("observed_product", sa.String(200)),
        sa.Column("observed_version", sa.String(64)),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "finding_id"],
            [
                "sentinel.findings.org_id",
                "sentinel.findings.engagement_id",
                "sentinel.findings.id",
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
            "finding_id",
            "service_id",
            "advisory_id",
            "advisory_version",
            name="uq_advisory_match",
        ),
        sa.CheckConstraint(
            "basis IN ('version_only', 'configuration', 'not_affected', 'unknown_version')",
            name="ck_advisory_match_basis",
        ),
        schema="sentinel",
    )
    op.execute("""
        CREATE TRIGGER advisory_matches_append_only
        BEFORE UPDATE OR DELETE ON sentinel.advisory_matches
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.advisory_matches ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.advisory_matches FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.advisory_matches TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, finding_id, service_id, advisory_id,
                      advisory_version, basis, observed_product, observed_version, created_by)
        ON sentinel.advisory_matches TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_advisory_matches ON sentinel.advisory_matches
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY add_advisory_matches ON sentinel.advisory_matches
        FOR INSERT TO sentinel_runtime WITH CHECK ({VISIBLE} AND created_by = {ACTOR})
    """)
    guard = _guard()
    marker = "        NEW.reviewed_at := now();"
    assert guard.count(marker) == 1
    op.execute(
        guard.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1).replace(
            marker, ADVISORY_RULE
        )
    )


def downgrade() -> None:
    op.execute(_guard().replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.drop_table("advisory_matches", schema="sentinel")
