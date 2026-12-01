"""Findings, affected instances and evidence links, all tenant- and engagement-bound.

A finding starts as a candidate. The database refuses 'confirmed' unless a reviewer
other than the author recorded a reason and at least one supporting evidence link exists.
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_findings"
down_revision = "0020_methodology_checks"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
STATUSES = ("candidate", "needs_evidence", "confirmed", "rejected", "duplicate")


def visible(table: str) -> str:
    return f"""
        org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
        AND EXISTS (
            SELECT 1 FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {table}.org_id AND engagement.id = {table}.engagement_id
        )
    """


def engagement_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["org_id", "engagement_id"],
        ["sentinel.engagements.org_id", "sentinel.engagements.id"],
    )


def bound_fk(column: str, table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["org_id", "engagement_id", column],
        [
            f"sentinel.{table}.org_id",
            f"sentinel.{table}.engagement_id",
            f"sentinel.{table}.id",
        ],
    )


GUARD = """
CREATE FUNCTION sentinel.protect_finding() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'findings cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status NOT IN ('candidate', 'needs_evidence') THEN
            RAISE EXCEPTION 'a new finding must start as a candidate' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF ROW(NEW.id, NEW.org_id, NEW.engagement_id, NEW.origin, NEW.created_by, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.org_id, OLD.engagement_id, OLD.origin, OLD.created_by,
                            OLD.created_at)
    THEN
        RAISE EXCEPTION 'finding identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.revision <> OLD.revision + 1 THEN
        RAISE EXCEPTION 'stale finding revision' USING ERRCODE = '40001';
    END IF;
    IF OLD.status IN ('rejected', 'duplicate') AND NEW.status <> OLD.status THEN
        RAISE EXCEPTION 'closed findings cannot be reopened in place' USING ERRCODE = '23514';
    END IF;
    IF NEW.status = 'confirmed' AND OLD.status <> 'confirmed' THEN
        IF NEW.reviewed_by IS NULL OR NEW.reviewed_by = NEW.created_by
           OR NEW.review_reason IS NULL OR length(btrim(NEW.review_reason)) < 10
           OR NOT EXISTS (
               SELECT 1 FROM sentinel.evidence_links AS link
               WHERE link.finding_id = NEW.id AND link.relation = 'supports'
           )
        THEN
            RAISE EXCEPTION 'confirmation needs an independent reviewer, reason and supporting evidence'
                USING ERRCODE = '23514';
        END IF;
        NEW.reviewed_at := now();
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "findings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("summary", sa.String(4000), nullable=False),
        sa.Column("check_id", sa.Uuid()),
        sa.Column("cwe", sa.String(16)),
        sa.Column("origin", sa.String(8), nullable=False),
        sa.Column("status", sa.String(14), nullable=False, server_default="candidate"),
        sa.Column("reviewed_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        sa.Column("review_reason", sa.String(2000)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        engagement_fk(),
        bound_fk("check_id", "methodology_checks"),
        sa.UniqueConstraint("org_id", "engagement_id", "id", name="uq_finding_binding"),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in STATUSES) + ")",
            name="ck_finding_status",
        ),
        sa.CheckConstraint(
            "origin IN ('analyst', 'model', 'rule')", name="ck_finding_origin"
        ),
        sa.CheckConstraint(
            "btrim(title) <> '' AND btrim(summary) <> ''", name="ck_finding_text"
        ),
        sa.CheckConstraint(
            "cwe IS NULL OR cwe ~ '^CWE-[0-9]{1,5}$'", name="ck_finding_cwe"
        ),
        schema="sentinel",
    )
    op.create_table(
        "finding_instances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid()),
        sa.Column(
            "instance_status", sa.String(12), nullable=False, server_default="unknown"
        ),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        bound_fk("finding_id", "findings"),
        bound_fk("asset_id", "assets"),
        bound_fk("service_id", "services"),
        sa.UniqueConstraint(
            "finding_id",
            "asset_id",
            "service_id",
            name="uq_finding_instance",
            postgresql_nulls_not_distinct=True,
        ),
        sa.UniqueConstraint(
            "org_id", "engagement_id", "id", name="uq_finding_instance_binding"
        ),
        sa.CheckConstraint(
            "instance_status IN ('affected', 'not_affected', 'unknown')",
            name="ck_finding_instance_status",
        ),
        schema="sentinel",
    )
    op.create_table(
        "evidence_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column("instance_id", sa.Uuid()),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid()),
        sa.Column("locator", sa.String(256), nullable=False),
        sa.Column("relation", sa.String(11), nullable=False),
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
        bound_fk("finding_id", "findings"),
        bound_fk("instance_id", "finding_instances"),
        bound_fk("artifact_id", "artifacts"),
        sa.ForeignKeyConstraint(["observation_id"], ["sentinel.observations.id"]),
        sa.CheckConstraint(
            "relation IN ('supports', 'contradicts', 'context')",
            name="ck_evidence_relation",
        ),
        schema="sentinel",
    )
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER finding_guard BEFORE INSERT OR UPDATE OR DELETE ON sentinel.findings
        FOR EACH ROW EXECUTE FUNCTION sentinel.protect_finding()
    """)
    for table in ("finding_instances", "evidence_links"):
        op.execute(f"""
            CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON sentinel.{table}
            FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
        """)
    grants = {
        "findings": "id, org_id, engagement_id, title, category, summary, check_id, cwe, "
        "origin, created_by",
        "finding_instances": "id, org_id, engagement_id, finding_id, asset_id, service_id, "
        "instance_status, created_by",
        "evidence_links": "id, org_id, engagement_id, finding_id, instance_id, artifact_id, "
        "observation_id, locator, relation, note, created_by",
    }
    for table, columns in grants.items():
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"GRANT SELECT ON sentinel.{table} TO sentinel_runtime")
        op.execute(f"GRANT INSERT ({columns}) ON sentinel.{table} TO sentinel_runtime")
        op.execute(f"""
            CREATE POLICY read_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING ({visible(table)})
        """)
        op.execute(f"""
            CREATE POLICY add_{table} ON sentinel.{table} FOR INSERT TO sentinel_runtime
            WITH CHECK ({visible(table)} AND created_by = {ACTOR})
        """)
    # A cited observation must come from the cited artifact, and the instance from the finding.
    op.execute("DROP POLICY add_evidence_links ON sentinel.evidence_links")
    op.execute(f"""
        CREATE POLICY add_evidence_links ON sentinel.evidence_links FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {visible("evidence_links")} AND created_by = {ACTOR}
            AND (observation_id IS NULL OR EXISTS (
                SELECT 1 FROM sentinel.observations AS observation
                WHERE observation.id = evidence_links.observation_id
                  AND observation.artifact_id = evidence_links.artifact_id))
            AND (instance_id IS NULL OR EXISTS (
                SELECT 1 FROM sentinel.finding_instances AS instance
                WHERE instance.id = evidence_links.instance_id
                  AND instance.finding_id = evidence_links.finding_id))
        )
    """)
    op.execute(
        "GRANT UPDATE (title, category, summary, cwe, status, reviewed_by, review_reason, "
        "revision) ON sentinel.findings TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY edit_findings ON sentinel.findings FOR UPDATE TO sentinel_runtime
        USING ({visible("findings")})
        WITH CHECK ({visible("findings")} AND (reviewed_by IS NULL OR reviewed_by = {ACTOR}))
    """)


def downgrade() -> None:
    op.drop_table("evidence_links", schema="sentinel")
    op.drop_table("finding_instances", schema="sentinel")
    op.drop_table("findings", schema="sentinel")
    op.execute("DROP FUNCTION sentinel.protect_finding()")
