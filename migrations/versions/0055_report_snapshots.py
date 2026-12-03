"""Immutable report data snapshots (M6-09).

A snapshot is the data a report is written from: the scope revision, methodology,
coverage and its limitations, and the reviewed findings with their evidence references,
fixed at one moment. Reports, exports and narrative drafts read a snapshot, never live
tables, so what was reviewed is exactly what is released.

The content is canonical JSON text (sorted keys, no insignificant whitespace) and the
database checks that `content_sha256` is the SHA-256 of exactly that text. Rows are
append-only: no role may update or delete one, and the API role may only insert rows
it creates for an engagement it leads. Revisions number 1, 2, ... per engagement.

Leads read their engagements' snapshots; organization reviewers read all of the
organization's, as they read findings and cited artifacts (0030), because final
approval (M6-13) is a reviewer decision.
"""

import sqlalchemy as sa
from alembic import op

revision = "0055_report_snapshots"
down_revision = "0054_cvss_rationale"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
VISIBLE = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = report_snapshots.org_id
          AND engagement.id = report_snapshots.engagement_id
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
CREATE FUNCTION sentinel.protect_report_snapshot() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'report snapshots are immutable' USING ERRCODE = '23514';
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "report_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("scope_revision", sa.Integer(), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "revision", name="uq_report_snapshot_revision"
        ),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_report_snapshot_binding"
        ),
        sa.CheckConstraint("revision >= 1", name="ck_report_snapshot_revision"),
        sa.CheckConstraint("scope_revision >= 1", name="ck_report_snapshot_scope"),
        sa.CheckConstraint(
            "schema_version = 'pn.report-snapshot.v1'", name="ck_report_snapshot_schema"
        ),
        # The stored hash is of exactly the stored text, and the text is a JSON object.
        sa.CheckConstraint(
            "content_sha256 = encode(sha256(convert_to(content, 'UTF8')), 'hex') "
            "AND content IS JSON OBJECT",
            name="ck_report_snapshot_content",
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_report_snapshots_engagement",
        "report_snapshots",
        ["org_id", "engagement_id", "created_at"],
        schema="sentinel",
    )
    op.execute(IMMUTABLE)
    op.execute("REVOKE ALL ON FUNCTION sentinel.protect_report_snapshot() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER report_snapshot_guard BEFORE UPDATE OR DELETE OR TRUNCATE
        ON sentinel.report_snapshots
        FOR EACH STATEMENT EXECUTE FUNCTION sentinel.protect_report_snapshot()
    """)
    op.execute("ALTER TABLE sentinel.report_snapshots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.report_snapshots FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.report_snapshots TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, revision, schema_version, scope_revision,
                      content, content_sha256, created_by)
        ON sentinel.report_snapshots TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_report_snapshots ON sentinel.report_snapshots
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY review_report_snapshots ON sentinel.report_snapshots
        FOR SELECT TO sentinel_runtime USING ({REVIEWER})
    """)
    op.execute(f"""
        CREATE POLICY add_report_snapshots ON sentinel.report_snapshots
        FOR INSERT TO sentinel_runtime
        WITH CHECK ({VISIBLE} AND created_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("report_snapshots", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_report_snapshot()")
