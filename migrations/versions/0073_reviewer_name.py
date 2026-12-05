"""The reviewer's name for a report (P-11 review).

Reports named reviewers by user ID, which means nothing to a client. Only owners
may read other users, and that stays so: `sentinel.finding_reviewer_name(uuid)`
returns just the display name of the person who reviewed one finding, and only
for a finding of the caller's organization that the caller is a member of.
"""

from alembic import op

revision = "0073_reviewer_name"
down_revision = "0072_observation_service_index"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

FUNCTION = f"""
CREATE FUNCTION sentinel.finding_reviewer_name(p_finding uuid)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog AS $$
    SELECT reviewer.display_name
    FROM sentinel.findings AS finding
    JOIN sentinel.memberships AS member
      ON member.org_id = finding.org_id AND member.user_id = {ACTOR}
    JOIN sentinel.users AS reviewer ON reviewer.id = finding.reviewed_by
    WHERE finding.id = p_finding AND finding.org_id = {TENANT}
$$;
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute(
        "REVOKE ALL ON FUNCTION sentinel.finding_reviewer_name(uuid) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.finding_reviewer_name(uuid) "
        "TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.finding_reviewer_name(uuid)")
