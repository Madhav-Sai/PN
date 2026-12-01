"""Manual duplicate merges: the source points at a same-engagement target and keeps its history."""

import sqlalchemy as sa
from alembic import op

revision = "0024_finding_duplicates"
down_revision = "0023_finding_uncertainty"
branch_labels = None
depends_on = None

TARGET_RULE = """
CREATE FUNCTION sentinel.check_duplicate_target() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status = 'duplicate' AND OLD.status <> 'duplicate' THEN
        IF NEW.duplicate_of IS NULL OR NEW.duplicate_of = NEW.id THEN
            RAISE EXCEPTION 'a duplicate must name another finding' USING ERRCODE = '23514';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM sentinel.findings AS target
            WHERE target.id = NEW.duplicate_of
              AND target.org_id = NEW.org_id AND target.engagement_id = NEW.engagement_id
              AND target.status NOT IN ('duplicate', 'rejected')
        ) THEN
            RAISE EXCEPTION 'merge target must be an open finding in the same engagement'
                USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.duplicate_of IS DISTINCT FROM OLD.duplicate_of THEN
        RAISE EXCEPTION 'duplicate_of is set only when marking a duplicate' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.add_column("findings", sa.Column("duplicate_of", sa.Uuid()), schema="sentinel")
    op.create_foreign_key(
        "fk_finding_duplicate_of",
        "findings",
        "findings",
        ["org_id", "engagement_id", "duplicate_of"],
        ["org_id", "engagement_id", "id"],
        source_schema="sentinel",
        referent_schema="sentinel",
    )
    op.create_check_constraint(
        "ck_finding_duplicate",
        "findings",
        "(status = 'duplicate') = (duplicate_of IS NOT NULL)",
        schema="sentinel",
    )
    op.execute(TARGET_RULE)
    op.execute("""
        CREATE TRIGGER finding_duplicate_target BEFORE UPDATE ON sentinel.findings
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_duplicate_target()
    """)
    op.execute("GRANT UPDATE (duplicate_of) ON sentinel.findings TO sentinel_runtime")


def downgrade() -> None:
    op.execute(
        "REVOKE UPDATE (duplicate_of) ON sentinel.findings FROM sentinel_runtime"
    )
    op.execute("DROP TRIGGER finding_duplicate_target ON sentinel.findings")
    op.execute("DROP FUNCTION sentinel.check_duplicate_target()")
    op.drop_constraint(
        "ck_finding_duplicate", "findings", schema="sentinel", type_="check"
    )
    op.drop_constraint(
        "fk_finding_duplicate_of", "findings", schema="sentinel", type_="foreignkey"
    )
    op.drop_column("findings", "duplicate_of", schema="sentinel")
