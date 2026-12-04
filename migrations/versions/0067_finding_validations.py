"""Manual validation of findings (P-07).

An analyst records how they checked a finding independently: the method, the
limitations of that check, and the evidence they collected themselves (a cited
note or file, never a parser record). Rows are append-only.

A model-proposed finding cannot be confirmed without such a validation, and the
reviewer who confirms it must be someone other than the validator, so a model
claim is never approved on the model's own citations or by one person alone.
"""

import sqlalchemy as sa
from alembic import op

revision = "0067_finding_validations"
down_revision = "0066_inconclusive_checks"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
METHODS = (
    "manual_reproduction",
    "configuration_review",
    "authenticated_check",
    "vendor_confirmation",
    "client_confirmation",
)
VISIBLE = """
    org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = finding_validations.org_id
          AND engagement.id = finding_validations.engagement_id
    )
"""

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
REVIEWER = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.memberships AS membership
        WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
          AND membership.role = 'reviewer'
    )
"""

RULE = """
CREATE FUNCTION sentinel.require_model_validation() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status = 'confirmed' AND OLD.status <> 'confirmed' AND NEW.origin = 'model'
       AND NOT EXISTS (
           SELECT 1 FROM sentinel.finding_validations AS v
           WHERE v.finding_id = NEW.id AND v.created_by <> NEW.reviewed_by
       )
    THEN
        RAISE EXCEPTION 'a model finding needs an independent manual validation'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


def upgrade() -> None:
    op.create_table(
        "finding_validations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("engagement_id", sa.Uuid(), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=False),
        sa.Column(
            "evidence_link_id",
            sa.Uuid(),
            sa.ForeignKey("sentinel.evidence_links.id"),
            nullable=False,
        ),
        sa.Column("method", sa.String(24), nullable=False),
        sa.Column("limitations", sa.String(2000), nullable=False),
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
            ["org_id", "engagement_id", "finding_id"],
            [
                "sentinel.findings.org_id",
                "sentinel.findings.engagement_id",
                "sentinel.findings.id",
            ],
        ),
        sa.CheckConstraint(
            "method IN (" + ", ".join(f"'{m}'" for m in METHODS) + ")",
            name="ck_finding_validation_method",
        ),
        sa.CheckConstraint(
            "length(btrim(limitations)) >= 4", name="ck_finding_validation_limitations"
        ),
        schema="sentinel",
    )
    op.create_index(
        "ix_sentinel_finding_validations_finding",
        "finding_validations",
        ["finding_id"],
        schema="sentinel",
    )
    op.execute("""
        CREATE TRIGGER finding_validations_append_only
        BEFORE UPDATE OR DELETE ON sentinel.finding_validations
        FOR EACH ROW EXECUTE FUNCTION sentinel.reject_inventory_change()
    """)
    op.execute("ALTER TABLE sentinel.finding_validations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE sentinel.finding_validations FORCE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT ON sentinel.finding_validations TO sentinel_runtime")
    op.execute(
        "GRANT INSERT (id, org_id, engagement_id, finding_id, evidence_link_id, method, "
        "limitations, created_by) ON sentinel.finding_validations TO sentinel_runtime"
    )
    op.execute(f"""
        CREATE POLICY read_finding_validations ON sentinel.finding_validations
        FOR SELECT TO sentinel_runtime USING ({VISIBLE})
    """)
    # Reviewers read through membership, as for findings (0026) and retests (0058).
    op.execute(f"""
        CREATE POLICY review_finding_validations ON sentinel.finding_validations
        FOR SELECT TO sentinel_runtime USING ({REVIEWER})
    """)
    # The cited evidence must support this finding and be collected independently:
    # a note or file cited by locator, not a parser observation.
    op.execute(f"""
        CREATE POLICY add_finding_validations ON sentinel.finding_validations
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {VISIBLE} AND created_by = {ACTOR}
            AND EXISTS (
                SELECT 1 FROM sentinel.evidence_links AS link
                WHERE link.id = finding_validations.evidence_link_id
                  AND link.finding_id = finding_validations.finding_id
                  AND link.relation = 'supports'
                  AND link.observation_id IS NULL
            )
        )
    """)
    op.execute(RULE)
    op.execute("""
        CREATE TRIGGER finding_model_validation BEFORE UPDATE ON sentinel.findings
        FOR EACH ROW EXECUTE FUNCTION sentinel.require_model_validation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER finding_model_validation ON sentinel.findings")
    op.execute("DROP FUNCTION sentinel.require_model_validation()")
    op.drop_table("finding_validations", schema="sentinel")
