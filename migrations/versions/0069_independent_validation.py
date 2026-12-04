"""Make manual validation actually independent (P-07 review, Major).

0067 accepted a validation citing any analyst link without a parser observation,
including a second link to the very scanner file the model had cited. Now the
cited evidence must be an artifact received after the finding was created (the
model's sources all predate its draft), and not revoked. A validation whose
evidence was revoked later no longer counts towards confirming a model finding.
The audit log keeps every validation (finding.validated) across a downgrade.
"""

from alembic import op

revision = "0069_independent_validation"
down_revision = "0068_business_context"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
VISIBLE = f"""
    org_id = {TENANT}
    AND EXISTS (
        SELECT 1 FROM sentinel.engagements AS engagement
        WHERE engagement.org_id = finding_validations.org_id
          AND engagement.id = finding_validations.engagement_id
    )
"""
LINK = """
    SELECT 1 FROM sentinel.evidence_links AS link
    WHERE link.id = finding_validations.evidence_link_id
      AND link.finding_id = finding_validations.finding_id
      AND link.relation = 'supports'
      AND link.observation_id IS NULL
"""
INDEPENDENT = """
      AND EXISTS (
          SELECT 1 FROM sentinel.artifacts AS a
          JOIN sentinel.findings AS f ON f.id = link.finding_id
          WHERE a.id = link.artifact_id AND a.state <> 'revoked'
            AND a.received_at > f.created_at
      )
"""


def policy(extra: str) -> str:
    return f"""
        CREATE POLICY add_finding_validations ON sentinel.finding_validations
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {VISIBLE} AND created_by = {ACTOR}
            AND EXISTS ({LINK}{extra})
        )
    """


def rule(counted: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION sentinel.require_model_validation() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog
AS $body$
BEGIN
    IF NEW.status = 'confirmed' AND OLD.status <> 'confirmed' AND NEW.origin = 'model'
       AND NOT EXISTS (
           SELECT 1 FROM sentinel.finding_validations AS v
           WHERE v.finding_id = NEW.id AND v.created_by <> NEW.reviewed_by{counted}
       )
    THEN
        RAISE EXCEPTION 'a model finding needs an independent manual validation'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$body$
"""


COUNTED = """
             AND NOT EXISTS (
                 SELECT 1 FROM sentinel.evidence_links AS link
                 JOIN sentinel.artifacts AS a ON a.id = link.artifact_id
                 WHERE link.id = v.evidence_link_id AND a.state = 'revoked')"""


def upgrade() -> None:
    op.execute("DROP POLICY add_finding_validations ON sentinel.finding_validations")
    op.execute(policy(INDEPENDENT))
    op.execute(rule(COUNTED))
    # New rows need a real description of what the check did not cover.
    op.execute(
        "ALTER TABLE sentinel.finding_validations ADD CONSTRAINT "
        "ck_finding_validation_limitations_10 CHECK (length(btrim(limitations)) >= 10) "
        "NOT VALID"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE sentinel.finding_validations "
        "DROP CONSTRAINT ck_finding_validation_limitations_10"
    )
    op.execute("DROP POLICY add_finding_validations ON sentinel.finding_validations")
    op.execute(policy(""))
    op.execute(rule(""))
