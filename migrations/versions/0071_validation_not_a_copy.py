"""A copy of a file the engagement already held is not independent (P-07 review).

0069 required validation evidence received after the finding was drafted. Uploads
are not deduplicated, so the same bytes uploaded again qualified. Now the evidence
must also differ in content (SHA-256) from every artifact of the engagement that
was received at or before the draft, the model's sources included.
"""

from alembic import op

revision = "0071_validation_not_a_copy"
down_revision = "0070_unsupported_imports"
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
BASE = """
    SELECT 1 FROM sentinel.evidence_links AS link
    WHERE link.id = finding_validations.evidence_link_id
      AND link.finding_id = finding_validations.finding_id
      AND link.relation = 'supports'
      AND link.observation_id IS NULL
      AND EXISTS (
          SELECT 1 FROM sentinel.artifacts AS a
          JOIN sentinel.findings AS f ON f.id = link.finding_id
          WHERE a.id = link.artifact_id AND a.state <> 'revoked'
            AND a.received_at > f.created_at{copy}
      )
"""
NOT_A_COPY = """
            AND NOT EXISTS (
                SELECT 1 FROM sentinel.artifacts AS earlier
                WHERE earlier.engagement_id = f.engagement_id
                  AND earlier.sha256 = a.sha256
                  AND earlier.received_at <= f.created_at
            )"""


def policy(copy: str) -> str:
    return f"""
        CREATE POLICY add_finding_validations ON sentinel.finding_validations
        FOR INSERT TO sentinel_runtime
        WITH CHECK (
            {VISIBLE} AND created_by = {ACTOR}
            AND EXISTS ({BASE.format(copy=copy)})
        )
    """


def upgrade() -> None:
    op.execute("DROP POLICY add_finding_validations ON sentinel.finding_validations")
    op.execute(policy(NOT_A_COPY))


def downgrade() -> None:
    op.execute("DROP POLICY add_finding_validations ON sentinel.finding_validations")
    op.execute(policy(""))
