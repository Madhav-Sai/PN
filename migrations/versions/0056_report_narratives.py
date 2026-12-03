"""Immutable AI narrative drafts of a report snapshot (M6-11).

A draft is generated from one snapshot and checked against it paragraph by paragraph;
each paragraph keeps its claims and the problems found, so a reviewer sees exactly
which claims are invalid. Drafts are append-only, hash-checked canonical JSON, read by
the engagement lead and organization reviewers, like the snapshot they belong to. A
draft is never the report: release (M6-13) needs a reviewer decision.
"""

import sqlalchemy as sa
from alembic import op

revision = "0056_report_narratives"
down_revision = "0055_report_snapshots"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
VISIBLE = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = report_narratives.org_id
          AND engagement.id = report_narratives.engagement_id
    )
"""
REVIEWER = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""

IMMUTABLE = """
CREATE FUNCTION sentinel.protect_report_narrative() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'report narratives are immutable' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "report_narratives",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("invalid_paragraphs", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        # A draft belongs to a snapshot of the same tenant and engagement.
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "snapshot_id"],
            [
                "sentinel.report_snapshots.org_id",
                "sentinel.report_snapshots.engagement_id",
                "sentinel.report_snapshots.id",
            ],
        ),
        sa.CheckConstraint(
            "schema_version = 'narrative-draft.v1'", name="ck_report_narrative_schema"
        ),
        sa.CheckConstraint(
            "invalid_paragraphs >= 0", name="ck_report_narrative_invalid"
        ),
        sa.CheckConstraint(
            "content_sha256 = encode(sha256(convert_to(content, 'UTF8')), 'hex') "
            "AND content IS JSON OBJECT",
            name="ck_report_narrative_content",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_report_narratives_snapshot",
        "report_narratives",
        ["org_id", "snapshot_id", "created_at"],
        schema="sentinel",
    )
    op.execute(IMMUTABLE)
    op.execute("REVOKE ALL ON FUNCTION sentinel.protect_report_narrative() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER report_narrative_guard BEFORE UPDATE OR DELETE OR TRUNCATE
        ON sentinel.report_narratives
        FOR EACH STATEMENT EXECUTE FUNCTION sentinel.protect_report_narrative()
    """)
    op.execute("ALTER TABLE sentinel.report_narratives ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.report_narratives FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.report_narratives TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, snapshot_id, schema_version,
                      prompt_version, provider, model, invalid_paragraphs, content,
                      content_sha256, created_by)
        ON sentinel.report_narratives TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_report_narratives ON sentinel.report_narratives
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY review_report_narratives ON sentinel.report_narratives
        FOR SELECT TO sentinel_runtime USING ({REVIEWER})
    """)
    op.execute(f"""
        CREATE POLICY add_report_narratives ON sentinel.report_narratives
        FOR INSERT TO sentinel_runtime
        WITH CHECK ({VISIBLE} AND created_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("report_narratives", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_report_narrative()")
