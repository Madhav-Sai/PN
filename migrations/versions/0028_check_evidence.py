"""Evidence for methodology checks. Pass, fail and partial need at least one citation."""

import sqlalchemy as sa
from alembic import op

revision = "0028_check_evidence"
down_revision = "0027_finding_revisions"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = check_evidence.org_id
          AND engagement.id = check_evidence.engagement_id
    )
"""

RULE = """
CREATE FUNCTION sentinel.require_check_evidence() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status IN ('pass', 'fail', 'partial') AND NOT EXISTS (
        SELECT 1 FROM sentinel.check_evidence AS evidence WHERE evidence.check_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'an assessed check needs cited evidence' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "check_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("check_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column(
            "observation_id", sa.Uuid(), sa.ForeignKey("sentinel.observations.id")
        ),
        sa.Column("locator", sa.String(256), nullable=False),
        sa.Column("note", sa.String(1000)),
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
            ["org_id", "engagement_id", "check_id"],
            [
                "sentinel.methodology_checks.org_id",
                "sentinel.methodology_checks.engagement_id",
                "sentinel.methodology_checks.id",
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
        schema="sentinel",
    )
    op.execute("""
        CREATE TRIGGER check_evidence_append_only BEFORE UPDATE OR DELETE ON sentinel.check_evidence
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.check_evidence ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.check_evidence FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.check_evidence TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, check_id, artifact_id, observation_id, locator,
                      note, created_by)
        ON sentinel.check_evidence TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_check_evidence ON sentinel.check_evidence
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY add_check_evidence ON sentinel.check_evidence
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {VISIBLE} AND created_by = {ACTOR}
            AND (observation_id IS NULL OR EXISTS (
                SELECT 1 FROM sentinel.observations AS observation
                WHERE observation.id = check_evidence.observation_id
                  AND observation.artifact_id = check_evidence.artifact_id))
        )
    """)
    op.execute(RULE)
    op.execute("""
        CREATE TRIGGER methodology_check_evidence BEFORE UPDATE ON sentinel.methodology_checks
        FOR EACH ROW EXECUTE FUNCTION sentinel.require_check_evidence()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER methodology_check_evidence ON sentinel.methodology_checks")
    op.execute("DROP FUNCTION sentinel.require_check_evidence()")
    op.drop_table("check_evidence", schema="sentinel")
