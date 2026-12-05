"""Reviewer names only for roles that can read findings (0073 review note).

0073 answered any member of the organization. Owners, analysts and clients cannot
read findings, so they no longer get a reviewer's name either: only leads and
reviewers, who see the finding itself.
"""

from alembic import op

revision = "0077_reviewer_name_roles"
down_revision = "0076_locator_no_oracle"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"


def function(roles: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION sentinel.finding_reviewer_name(p_finding uuid)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog AS $$
    SELECT reviewer.display_name
    FROM sentinel.findings AS finding
    JOIN sentinel.memberships AS member
      ON member.org_id = finding.org_id AND member.user_id = {ACTOR}{roles}
    JOIN sentinel.users AS reviewer ON reviewer.id = finding.reviewed_by
    WHERE finding.id = p_finding AND finding.org_id = {TENANT}
$$;
"""


def upgrade() -> None:
    op.execute(function("\n     AND member.role IN ('lead', 'reviewer')"))


def downgrade() -> None:
    op.execute(function(""))
