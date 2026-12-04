"""Let release checks see whether a snapshot's scope was revoked (P-01).

Only the engagement lead can read scope revisions, so a reviewer's release check
could not see a revocation and failed open. `sentinel.snapshot_scope_status(uuid)`
returns just the status of the scope revision one snapshot rests on, and only to a
member of the snapshot's organization in the current tenant context. Rules and
every other scope field stay lead-only.
"""

from alembic import op

revision = "0064_snapshot_scope_status"
down_revision = "0063_evidence_revocation"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"

STATUS = f"""
CREATE FUNCTION sentinel.snapshot_scope_status(p_snapshot uuid)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog AS $$
    SELECT scope.status
    FROM sentinel.report_snapshots AS snapshot
    JOIN sentinel.memberships AS member
      ON member.org_id = snapshot.org_id AND member.user_id = {ACTOR}
    JOIN sentinel.scope_revisions AS scope
      ON scope.org_id = snapshot.org_id
     AND scope.engagement_id = snapshot.engagement_id
     AND scope.revision = snapshot.scope_revision
    WHERE snapshot.id = p_snapshot AND snapshot.org_id = {TENANT}
$$;
"""


def upgrade() -> None:
    op.execute(STATUS)
    op.execute(
        "REVOKE ALL ON FUNCTION sentinel.snapshot_scope_status(uuid) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.snapshot_scope_status(uuid) "
        "TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.snapshot_scope_status(uuid)")
