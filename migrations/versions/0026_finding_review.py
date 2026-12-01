"""Reviewer decisions on findings: confirm, reject or return for evidence, always with reason."""

from alembic import op

revision = "0026_finding_review"
down_revision = "0025_finding_cvss"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

DECISION_RULE = """
CREATE FUNCTION sentinel.check_review_decision() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status
       AND NEW.status IN ('confirmed', 'rejected')
    THEN
        IF NEW.reviewed_by IS NULL OR NOT EXISTS (
            SELECT 1 FROM sentinel.memberships AS membership
            WHERE membership.org_id = NEW.org_id AND membership.user_id = NEW.reviewed_by
              AND membership.role = 'reviewer'
        ) THEN
            RAISE EXCEPTION 'only an organization reviewer may decide a finding'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.review_reason IS NULL OR length(btrim(NEW.review_reason)) < 10 THEN
            RAISE EXCEPTION 'a review decision needs a reason' USING ERRCODE = '23514';
        END IF;
        NEW.reviewed_at := now();
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.execute(DECISION_RULE)
    op.execute("""
        CREATE TRIGGER finding_review_decision BEFORE UPDATE ON sentinel.findings
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_review_decision()
    """)
    reviewer = f"""
        EXISTS (
            SELECT 1 FROM sentinel.memberships AS membership
            WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
              AND membership.role = 'reviewer'
        )
    """
    op.execute(f"""
        CREATE POLICY review_decide_findings ON sentinel.findings FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND {reviewer})
        WITH CHECK (org_id = {TENANT} AND {reviewer} AND reviewed_by = {ACTOR})
    """)


def downgrade() -> None:
    op.execute("DROP POLICY review_decide_findings ON sentinel.findings")
    op.execute("DROP TRIGGER finding_review_decision ON sentinel.findings")
    op.execute("DROP FUNCTION sentinel.check_review_decision()")
