"""Export ledger for draft findings sent to an external reporting tool (M6-16).

One row per (release, finding, target project). The row is written before the remote
call, so a crash or a lost response leaves a record; a retry first looks the finding
up on the remote side by its PN finding ID and adopts it, so it never creates a second
copy. While one request talks to the remote about a finding in a project, it holds a claim
on (finding, project) in `export_claims`, whatever the release, so no two concurrent
requests (a retry, or the original and an amending release) both look up and create. The hash of what the remote held after our last write tells an analyst's edit
from ours: an edited remote finding becomes a conflict and is never overwritten; a
deleted one needs a person. Rows are never deleted.
"""

import sqlalchemy as sa
from alembic import op

revision = "0059_export_records"
down_revision = "0058_retests"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
VISIBLE = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = export_records.org_id
          AND engagement.id = export_records.engagement_id
    )
"""
STATES = ("pending", "created", "updated", "unchanged", "conflict", "manual")


def upgrade() -> None:
    op.create_table(
        "export_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("project_ref", sa.String(128), nullable=False),
        sa.Column("remote_id", sa.String(128)),
        sa.Column("state", sa.String(9), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("remote_sha256", sa.String(64)),
        sa.Column("detail", sa.String(500)),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        # The release must be of the same tenant and engagement.
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id", "release_id"],
            [
                "sentinel.report_releases.org_id",
                "sentinel.report_releases.engagement_id",
                "sentinel.report_releases.id",
            ],
        ),
        sa.UniqueConstraint(
            "release_id", "finding_id", "project_ref", name="uq_export_record"
        ),
        sa.CheckConstraint(
            "state IN (" + ", ".join(f"'{s}'" for s in STATES) + ")",
            name="ck_export_record_state",
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'manual') OR remote_id IS NOT NULL",
            name="ck_export_record_remote",
        ),
        schema="sentinel",
    )
    op.execute("""
        CREATE FUNCTION sentinel.protect_export_records() RETURNS trigger
        LANGUAGE plpgsql SET search_path TO pg_catalog
        AS $body$
        BEGIN
            RAISE EXCEPTION 'export records are never deleted' USING ERRCODE = '23514';
        END
        $body$
    """)
    op.execute("REVOKE ALL ON FUNCTION sentinel.protect_export_records() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER export_records_no_delete BEFORE DELETE OR TRUNCATE
        ON sentinel.export_records
        FOR EACH STATEMENT EXECUTE FUNCTION sentinel.protect_export_records()
    """)
    op.execute("ALTER TABLE sentinel.export_records ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.export_records FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.export_records TO sentinel_runtime")
    op.execute("""
        GRANT INSERT (id, org_id, engagement_id, release_id, finding_id, project_ref,
                      state, payload_sha256, created_by)
        ON sentinel.export_records TO sentinel_runtime
    """)
    op.execute("""
        GRANT UPDATE (remote_id, state, payload_sha256, remote_sha256, detail, updated_at)
        ON sentinel.export_records TO sentinel_runtime
    """)
    op.execute(f"""
        CREATE POLICY read_export_records ON sentinel.export_records
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    op.execute(f"""
        CREATE POLICY add_export_records ON sentinel.export_records
        FOR INSERT TO sentinel_runtime
        WITH CHECK ({VISIBLE} AND created_by = {ACTOR} AND state = 'pending')
    """)
    op.execute(f"""
        CREATE POLICY update_export_records ON sentinel.export_records
        FOR UPDATE TO sentinel_runtime USING ({VISIBLE}) WITH CHECK ({VISIBLE})
    """)

    op.create_table(
        "export_claims",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("project_ref", sa.String(128), nullable=False),
        sa.Column("claimed_until", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("org_id", "finding_id", "project_ref"),
        sa.ForeignKeyConstraint(
            ["org_id", "engagement_id"],
            ["sentinel.engagements.org_id", "sentinel.engagements.id"],
        ),
        schema="sentinel",
    )
    claims = VISIBLE.replace("export_records.", "export_claims.")
    op.execute("ALTER TABLE sentinel.export_claims ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.export_claims FORCE ROW LEVEL SECURITY")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE (claimed_until) ON sentinel.export_claims "
        "TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY use_export_claims ON sentinel.export_claims FOR ALL
        TO sentinel_runtime USING ({claims}) WITH CHECK ({claims})
    """)


def downgrade() -> None:
    op.drop_table("export_claims", schema="sentinel")
    op.drop_table("export_records", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_export_records()")
