"""Immutable snapshots of every finding revision, including its evidence at that time."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0027_finding_revisions"
down_revision = "0026_finding_review"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"

# Runs as the table owner: the API role can read revisions but never write them.
SNAPSHOT = """
CREATE FUNCTION sentinel.snapshot_finding() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
BEGIN
    INSERT INTO sentinel.finding_revisions
        (org_id, engagement_id, finding_id, revision, status, snapshot, changed_by)
    VALUES (
        NEW.org_id, NEW.engagement_id, NEW.id, NEW.revision, NEW.status,
        jsonb_build_object(
            'finding', to_jsonb(NEW),
            'instances', coalesce((
                SELECT jsonb_agg(to_jsonb(i) ORDER BY i.id)
                FROM sentinel.finding_instances AS i WHERE i.finding_id = NEW.id), '[]'::jsonb),
            'evidence', coalesce((
                SELECT jsonb_agg(to_jsonb(e) ORDER BY e.created_at, e.id)
                FROM sentinel.evidence_links AS e WHERE e.finding_id = NEW.id), '[]'::jsonb)
        ),
        NULLIF(current_setting('sentinel.user_id', true), '')::uuid
    );
    RETURN NULL;
END
$body$
"""

# Changing what a confirmed finding says sends it back for review.
REREVIEW = """
CREATE FUNCTION sentinel.rereview_on_edit() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF OLD.status = 'confirmed' AND NEW.status = 'confirmed'
       AND ROW(NEW.title, NEW.category, NEW.summary, NEW.cwe, NEW.cvss_vector)
           IS DISTINCT FROM ROW(OLD.title, OLD.category, OLD.summary, OLD.cwe, OLD.cvss_vector)
    THEN
        NEW.status := 'candidate';
        NEW.reviewed_by := NULL;
        NEW.review_reason := NULL;
        NEW.reviewed_at := NULL;
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "finding_revisions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(14), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("changed_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column(
            "changed_at",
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
        sa.UniqueConstraint("finding_id", "revision", name="uq_finding_revision"),
        schema="sentinel",
    )
    op.execute(SNAPSHOT)
    op.execute(REREVIEW)
    op.execute("REVOKE ALL ON FUNCTION sentinel.snapshot_finding() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER finding_rereview BEFORE UPDATE ON sentinel.findings
        FOR EACH ROW EXECUTE FUNCTION sentinel.rereview_on_edit()
    """)
    op.execute("""
        CREATE TRIGGER finding_snapshot AFTER INSERT OR UPDATE ON sentinel.findings
        FOR EACH ROW EXECUTE FUNCTION sentinel.snapshot_finding()
    """)
    op.execute("""
        CREATE TRIGGER finding_revisions_append_only
        BEFORE UPDATE OR DELETE ON sentinel.finding_revisions
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    # RLS without FORCE: the owner-run snapshot trigger writes, the API role only reads.
    op.execute("ALTER TABLE sentinel.finding_revisions ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.finding_revisions TO sentinel_runtime")
    op.execute(f"""
        CREATE POLICY read_finding_revisions ON sentinel.finding_revisions
        FOR SELECT TO sentinel_runtime
        USING (
            org_id = {TENANT} AND (
                EXISTS (
                    SELECT 1 FROM sentinel.engagements AS engagement
                    WHERE engagement.org_id = finding_revisions.org_id
                      AND engagement.id = finding_revisions.engagement_id)
                OR EXISTS (
                    SELECT 1 FROM sentinel.memberships AS membership
                    WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
                      AND membership.role = 'reviewer')
            )
        )
    """)
    op.execute(
        "INSERT INTO sentinel.finding_revisions "
        "(org_id, engagement_id, finding_id, revision, status, snapshot) "
        "SELECT org_id, engagement_id, id, revision, status, "
        "jsonb_build_object('finding', to_jsonb(f), 'instances', '[]'::jsonb, "
        "'evidence', '[]'::jsonb, 'backfilled', true) FROM sentinel.findings AS f"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER finding_snapshot ON sentinel.findings")
    op.execute("DROP TRIGGER finding_rereview ON sentinel.findings")
    op.drop_table("finding_revisions", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.rereview_on_edit()")
    op.execute("DROP FUNCTION sentinel.snapshot_finding()")
