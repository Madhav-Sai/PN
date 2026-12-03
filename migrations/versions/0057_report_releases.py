"""Final report releases and amendments (M6-13).

A release records a reviewer's decision that one snapshot (and optionally one
narrative draft) is the report. It is append-only like the snapshot it names: a
correction is a new release of a newer snapshot that amends the previous release, and
nothing earlier changes. Row security lets only an organization reviewer insert one,
as themselves; the API also requires the release checks (M6-12) to pass at that
moment and records `qa_passed`, which the database requires to be true.
"""

import sqlalchemy as sa
from alembic import op

revision = "0057_report_releases"
down_revision = "0056_report_narratives"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
VISIBLE = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = report_releases.org_id
          AND engagement.id = report_releases.engagement_id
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

GUARD = """
CREATE FUNCTION sentinel.protect_report_release() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    RAISE EXCEPTION 'report releases are immutable' USING ERRCODE = '23514';
END
$body$
"""

# A release names the snapshot's exact content, and an amendment names a release of
# the same engagement with an older snapshot revision. Checked as the owner, because
# a reviewer cannot read the engagement row and need not see every earlier release.
CONSISTENT = """
CREATE FUNCTION sentinel.check_report_release() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    snap record;
    previous record;
BEGIN
    SELECT s.revision, s.content_sha256 INTO snap
    FROM sentinel.report_snapshots AS s
    WHERE s.org_id = NEW.org_id AND s.engagement_id = NEW.engagement_id
      AND s.id = NEW.snapshot_id;
    IF NOT FOUND OR snap.content_sha256 <> NEW.snapshot_sha256 THEN
        RAISE EXCEPTION 'release must name the snapshot content' USING ERRCODE = '23514';
    END IF;
    IF NEW.narrative_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM sentinel.report_narratives AS n
        WHERE n.id = NEW.narrative_id AND n.snapshot_id = NEW.snapshot_id
    ) THEN
        RAISE EXCEPTION 'the draft must belong to the released snapshot'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.amends_release_id IS NULL THEN
        IF EXISTS (SELECT 1 FROM sentinel.report_releases AS r
                   WHERE r.org_id = NEW.org_id AND r.engagement_id = NEW.engagement_id) THEN
            RAISE EXCEPTION 'a released report changes only by amendment'
                USING ERRCODE = '23505';
        END IF;
    ELSE
        SELECT r.id, s.revision AS snapshot_revision INTO previous
        FROM sentinel.report_releases AS r
        JOIN sentinel.report_snapshots AS s ON s.id = r.snapshot_id
        WHERE r.org_id = NEW.org_id AND r.engagement_id = NEW.engagement_id
          AND r.id = NEW.amends_release_id;
        IF NOT FOUND OR previous.snapshot_revision >= snap.revision THEN
            RAISE EXCEPTION 'an amendment releases a newer snapshot of the same engagement'
                USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT 1 FROM sentinel.report_releases AS r
                   WHERE r.amends_release_id = NEW.amends_release_id) THEN
            RAISE EXCEPTION 'that release was already amended' USING ERRCODE = '23505';
        END IF;
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "report_releases",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("narrative_id", sa.Uuid()),
        sa.Column("amends_release_id", sa.Uuid()),
        sa.Column("reason", sa.String(2000), nullable=False),
        sa.Column("qa_passed", sa.Boolean(), nullable=False),
        sa.Column(
            "approved_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "approved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "snapshot_id"],
            [
                "sentinel.report_snapshots.org_id",
                "sentinel.report_snapshots.engagement_id",
                "sentinel.report_snapshots.id",
            ],
        ),
        sa.ForeignKeyConstraint(["narrative_id"], ["sentinel.report_narratives.id"]),
        sa.ForeignKeyConstraint(["amends_release_id"], ["sentinel.report_releases.id"]),
        sa.UniqueConstraint("amends_release_id", name="uq_report_release_amends_once"),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_report_release_binding"
        ),
        sa.CheckConstraint("qa_passed", name="ck_report_release_qa"),
        sa.CheckConstraint(
            "length(btrim(reason)) >= 10", name="ck_report_release_reason"
        ),
        schema="sentinel",
    )
    # One first release per engagement, even under concurrent inserts.
    op.create_index(
        "uq_report_release_first",
        "report_releases",
        ["org_id", "engagement_id"],
        unique=True,
        postgresql_where=sa.text("amends_release_id IS NULL"),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_report_releases_engagement",
        "report_releases",
        ["org_id", "engagement_id", "approved_at"],
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute(CONSISTENT)
    for name in ("protect_report_release", "check_report_release"):
        op.execute(f"REVOKE ALL ON FUNCTION sentinel.{name}() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER report_release_guard BEFORE UPDATE OR DELETE OR TRUNCATE
        ON sentinel.report_releases
        FOR EACH STATEMENT EXECUTE FUNCTION sentinel.protect_report_release()
    """)
    op.execute("""
        CREATE TRIGGER report_release_consistent BEFORE INSERT ON sentinel.report_releases
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_report_release()
    """)
    # The checking function runs as its owner; let it read what it checks.
    for table in ("report_snapshots", "report_narratives", "report_releases"):
        op.execute(
            f"CREATE POLICY release_check_{table} ON sentinel.{table} "
            "FOR SELECT TO CURRENT_USER USING (true)"
        )
    op.execute("""
        ALTER FUNCTION sentinel.check_report_release() SECURITY DEFINER
    """)
    op.execute("ALTER TABLE sentinel.report_releases ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.report_releases FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.report_releases TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, snapshot_id, snapshot_sha256,
                      narrative_id, amends_release_id, reason, qa_passed, approved_by)
        ON sentinel.report_releases TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_report_releases ON sentinel.report_releases
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY review_report_releases ON sentinel.report_releases
        FOR SELECT TO sentinel_runtime USING ({REVIEWER})
    """)
    op.execute(f"""
        CREATE POLICY release_report_releases ON sentinel.report_releases
        FOR INSERT TO sentinel_runtime
        WITH CHECK ({REVIEWER} AND approved_by = {ACTOR})
    """)


def downgrade() -> None:
    op.drop_table("report_releases", schema="sentinel")
    for table in ("report_snapshots", "report_narratives"):
        op.execute(f"DROP POLICY release_check_{table} ON sentinel.{table}")
    op.execute("DROP FUNCTION sentinel.check_report_release()")
    op.execute("DROP FUNCTION sentinel.protect_report_release()")
