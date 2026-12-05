"""The locator check reveals nothing about rows the caller cannot cite (Q-06 review).

0074's definer trigger compared locators for any observation it could find, so a
wrong locator on another tenant's or a revoked observation answered "mismatch"
where a right one answered with the usual refusal: an existence oracle. Now it
compares only when the observation belongs to the same organization, engagement
and cited artifact and is not revoked, which is exactly when the other rules would
accept the citation. Otherwise it stays silent and those rules refuse as before.
"""

from alembic import op

revision = "0076_locator_no_oracle"
down_revision = "0075_object_in_tenant"
branch_labels = None
depends_on = None


def function(guarded: bool) -> str:
    match = (
        """
      AND o.org_id = NEW.org_id AND o.engagement_id = NEW.engagement_id
      AND o.artifact_id = NEW.artifact_id
      AND NOT EXISTS (SELECT 1 FROM sentinel.artifacts AS a
                      WHERE a.id = o.artifact_id AND a.state = 'revoked')"""
        if guarded
        else ""
    )
    return f"""
CREATE OR REPLACE FUNCTION sentinel.check_evidence_locator() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog AS $$
DECLARE
    recorded text;
BEGIN
    IF NEW.observation_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT o.locator INTO recorded FROM sentinel.observations AS o
    WHERE o.id = NEW.observation_id{match};
    IF FOUND AND recorded IS DISTINCT FROM NEW.locator THEN
        RAISE EXCEPTION 'evidence_locator_mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.execute(function(True))


def downgrade() -> None:
    op.execute(function(False))
