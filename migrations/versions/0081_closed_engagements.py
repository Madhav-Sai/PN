"""Closed engagement IDs for the inbox (review 2026-12-06).

Only leads may read engagement rows, so the inbox could not leave out work in
closed engagements for reviewers and owners. This function returns the IDs of the
caller's organization's closed engagements, and only to a staff member of that
organization (not the client role, which has no inbox): no names, no other columns, nothing from another tenant.
"""

from alembic import op

revision = "0081_closed_engagements"
down_revision = "0080_queued_imports"
branch_labels = None
depends_on = None

TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(f"""
        CREATE FUNCTION sentinel.closed_engagement_ids() RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog AS $$
            SELECT engagement.id FROM sentinel.engagements AS engagement
            WHERE engagement.org_id = {TENANT} AND engagement.status = 'closed'
              AND EXISTS (
                  SELECT 1 FROM sentinel.memberships AS membership
                  WHERE membership.org_id = {TENANT} AND membership.user_id = {ACTOR}
                    AND membership.role <> 'client'
              )
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION sentinel.closed_engagement_ids() FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.closed_engagement_ids() TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.closed_engagement_ids()")
