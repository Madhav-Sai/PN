"""The locator check runs with the caller's rights (Q-06 re-review).

0076 guarded the definer trigger with the organization and engagement the new row
itself names, which a connection can set to another tenant's values; at the
database level a wrong locator then answered differently from a right one. As
SECURITY INVOKER the trigger reads observations under the caller's row security:
an observation the caller cannot see (another tenant, another engagement, or
revoked evidence) is simply not found, and the caller's other rules refuse the
row the same way whatever locator was guessed. Callers who insert evidence (the
engagement's lead) can read its observations, so the check still applies to them.
"""

from alembic import op

revision = "0078_locator_invoker"
down_revision = "0077_reviewer_name_roles"
branch_labels = None
depends_on = None

FUNCTION = """
CREATE OR REPLACE FUNCTION sentinel.check_evidence_locator() RETURNS trigger
LANGUAGE plpgsql SECURITY {security} SET search_path TO pg_catalog AS $$
DECLARE
    recorded text;
BEGIN
    IF NEW.observation_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT o.locator INTO recorded FROM sentinel.observations AS o
    WHERE o.id = NEW.observation_id{guard};
    IF FOUND AND recorded IS DISTINCT FROM NEW.locator THEN
        RAISE EXCEPTION 'evidence_locator_mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
"""
GUARD_0076 = """
      AND o.org_id = NEW.org_id AND o.engagement_id = NEW.engagement_id
      AND o.artifact_id = NEW.artifact_id
      AND NOT EXISTS (SELECT 1 FROM sentinel.artifacts AS a
                      WHERE a.id = o.artifact_id AND a.state = 'revoked')"""


def upgrade() -> None:
    op.execute(
        FUNCTION.format(
            security="INVOKER",
            guard="\n      AND o.artifact_id = NEW.artifact_id",
        )
    )


def downgrade() -> None:
    op.execute(FUNCTION.format(security="DEFINER", guard=GUARD_0076))
