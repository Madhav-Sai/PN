"""Fixes from the third independent review.

- Leads can again edit, score and merge findings a reviewer returned for evidence, while
  reviewer attribution can only change through a review decision.
- Patch-applicability findings need an advisory assessment before confirmation.
- Not-applicable checks only reduce the coverage denominator after a reviewer approves.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0030_third_review_fixes"
down_revision = "0029_budget_ledger"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
VISIBLE = """
    org_id = {tenant}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = {table}.org_id AND engagement.id = {table}.engagement_id
    )
"""
REVIEWER = f"""
    EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""

DECISION_RULE = """
CREATE OR REPLACE FUNCTION sentinel.check_review_decision() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
DECLARE
    attributed boolean := NEW.reviewed_by IS NOT NULL AND (
        NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by
        OR NEW.review_reason IS DISTINCT FROM OLD.review_reason);
BEGIN
    IF attributed THEN
        -- Recording who decided is itself a decision: only by a reviewer, with reason.
        IF NEW.status NOT IN ('confirmed', 'rejected', 'needs_evidence') OR NOT EXISTS (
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
    ELSIF NEW.status IS DISTINCT FROM OLD.status AND NEW.status IN ('confirmed', 'rejected') THEN
        RAISE EXCEPTION 'only an organization reviewer may decide a finding'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.status = 'confirmed' AND OLD.status <> 'confirmed'
       AND NEW.category = 'patch_applicability'
       AND NOT EXISTS (
           SELECT 1 FROM sentinel.advisory_matches AS m WHERE m.finding_id = NEW.id
       )
    THEN
        RAISE EXCEPTION 'a patch applicability finding needs an advisory assessment'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""

NA_RULE = """
CREATE FUNCTION sentinel.check_na_approval() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status IS DISTINCT FROM OLD.status OR NEW.rationale IS DISTINCT FROM OLD.rationale THEN
        -- Any change to the decision withdraws an earlier approval.
        IF NEW.na_approved_by IS NOT DISTINCT FROM OLD.na_approved_by THEN
            NEW.na_approved_by := NULL;
            NEW.na_approved_at := NULL;
        END IF;
    END IF;
    IF NEW.na_approved_by IS NOT NULL AND NEW.na_approved_by IS DISTINCT FROM OLD.na_approved_by THEN
        -- Approving changes nothing else: the decision itself stays the lead's.
        IF ROW(NEW.status, NEW.rationale, NEW.decided_by)
           IS DISTINCT FROM ROW(OLD.status, OLD.rationale, OLD.decided_by)
           OR NEW.status <> 'not_applicable' OR NEW.na_approved_by = NEW.decided_by
           OR NOT EXISTS (
               SELECT 1 FROM sentinel.memberships AS membership
               WHERE membership.org_id = NEW.org_id AND membership.user_id = NEW.na_approved_by
                 AND membership.role = 'reviewer')
        THEN
            RAISE EXCEPTION 'only another organization reviewer may approve not-applicable'
                USING ERRCODE = '23514';
        END IF;
        NEW.na_approved_at := now();
    END IF;
    RETURN NEW;
END
$body$
"""


def _load(name: str):
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    findings = VISIBLE.format(tenant=TENANT, table="findings")
    op.execute("DROP POLICY edit_findings ON sentinel.findings")
    op.execute(f"""
        CREATE POLICY edit_findings ON sentinel.findings FOR UPDATE TO sentinel_runtime
        USING ({findings})
        WITH CHECK (
            {findings}
            AND (reviewed_by IS NULL OR reviewed_by = {ACTOR}
                 OR status IN ('candidate', 'needs_evidence', 'duplicate'))
        )
    """)
    op.execute(DECISION_RULE)

    op.add_column(
        "methodology_checks",
        sa.Column("na_approved_by", sa.Uuid(), sa.ForeignKey("sentinel.users.id")),
        schema="sentinel",
    )
    op.add_column(
        "methodology_checks",
        sa.Column("na_approved_at", sa.DateTime(timezone=True)),
        schema="sentinel",
    )
    op.execute(NA_RULE)
    op.execute("""
        CREATE TRIGGER methodology_check_na_approval BEFORE UPDATE ON sentinel.methodology_checks
        FOR EACH ROW EXECUTE FUNCTION sentinel.check_na_approval()
    """)
    op.execute(
        "GRANT UPDATE (na_approved_by, na_approved_at) ON sentinel.methodology_checks "
        "TO sentinel_runtime"
    )
    # Reviewers inspect cited sources: artifact metadata and redacted derivatives.
    # Raw downloads remain lead-only through the download permission.
    for table in ("artifacts", "artifact_derivatives"):
        op.execute(f"""
            CREATE POLICY review_{table} ON sentinel.{table} FOR SELECT TO sentinel_runtime
            USING (org_id = {TENANT} AND {REVIEWER})
        """)
    op.execute(f"""
        CREATE POLICY review_methodology_checks ON sentinel.methodology_checks
        FOR SELECT TO sentinel_runtime USING (org_id = {TENANT} AND {REVIEWER})
    """)
    op.execute(f"""
        CREATE POLICY approve_na_methodology_checks ON sentinel.methodology_checks
        FOR UPDATE TO sentinel_runtime
        USING (org_id = {TENANT} AND {REVIEWER})
        WITH CHECK (org_id = {TENANT} AND {REVIEWER} AND na_approved_by = {ACTOR})
    """)


def downgrade() -> None:
    for table in ("artifacts", "artifact_derivatives"):
        op.execute(f"DROP POLICY review_{table} ON sentinel.{table}")
    op.execute(
        "DROP POLICY approve_na_methodology_checks ON sentinel.methodology_checks"
    )
    op.execute("DROP POLICY review_methodology_checks ON sentinel.methodology_checks")
    op.execute(
        "REVOKE UPDATE (na_approved_by, na_approved_at) ON sentinel.methodology_checks "
        "FROM sentinel_runtime"
    )
    op.execute(
        "DROP TRIGGER methodology_check_na_approval ON sentinel.methodology_checks"
    )
    op.execute("DROP FUNCTION sentinel.check_na_approval()")
    op.drop_column("methodology_checks", "na_approved_at", schema="sentinel")
    op.drop_column("methodology_checks", "na_approved_by", schema="sentinel")
    op.execute(
        _load("0026_finding_review").DECISION_RULE.replace(
            "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
        )
    )
    findings = VISIBLE.format(tenant=TENANT, table="findings")
    op.execute("DROP POLICY edit_findings ON sentinel.findings")
    op.execute(f"""
        CREATE POLICY edit_findings ON sentinel.findings FOR UPDATE TO sentinel_runtime
        USING ({findings})
        WITH CHECK ({findings} AND (reviewed_by IS NULL OR reviewed_by = {ACTOR}))
    """)
