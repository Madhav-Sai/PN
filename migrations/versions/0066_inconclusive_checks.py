"""A distinct "inconclusive" check outcome (P-04).

The six outcomes are now pass, fail, partial, blocked, not applicable and
inconclusive; "pending" is shown as "not assessed". Inconclusive means the analyst
examined evidence that does not decide the check, so it needs both cited evidence
and a written reason. It never counts as assessed: only pass and fail do.
Downgrade turns inconclusive into partial, the closest earlier outcome: evidence
and reason are kept, and neither counts as assessed.
"""

from alembic import op

revision = "0066_inconclusive_checks"
down_revision = "0065_revoked_inventory"
branch_labels = None
depends_on = None

OLD = ("pending", "pass", "fail", "partial", "blocked", "not_applicable")
NEW = (*OLD, "inconclusive")


def rule(evidenced: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{s}'" for s in evidenced)
    return f"""
CREATE OR REPLACE FUNCTION sentinel.require_check_evidence() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status IN ({listed}) AND NOT EXISTS (
        SELECT 1 FROM sentinel.check_evidence AS evidence WHERE evidence.check_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'an assessed check needs cited evidence' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def constraints(statuses: tuple[str, ...], reasoned: tuple[str, ...]) -> None:
    table = "sentinel.methodology_checks"
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_methodology_check_status")
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT ck_methodology_check_rationale")
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT ck_methodology_check_status CHECK "
        "(status IN (" + ", ".join(f"'{s}'" for s in statuses) + "))"
    )
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT ck_methodology_check_rationale CHECK "
        "(status NOT IN (" + ", ".join(f"'{s}'" for s in reasoned) + ") "
        "OR (rationale IS NOT NULL AND length(btrim(rationale)) >= 10))"
    )


def upgrade() -> None:
    constraints(NEW, ("not_applicable", "blocked", "inconclusive"))
    op.execute(rule(("pass", "fail", "partial", "inconclusive")))


def downgrade() -> None:
    # The closest earlier outcome: evidence-backed, never counted as assessed.
    # Evidence and reason are kept; the status-change trigger records it.
    op.execute(
        "UPDATE sentinel.methodology_checks SET status = 'partial', version = version + 1 "
        "WHERE status = 'inconclusive'"
    )
    op.execute(rule(("pass", "fail", "partial")))
    constraints(OLD, ("not_applicable", "blocked"))
