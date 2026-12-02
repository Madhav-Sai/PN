"""The scope and engagement an approval names, for the reviewer deciding it (M6-04).

An approval binds one scope revision. A reviewer must see that exact revision
(targets, exclusions, window, authorization reference) and the engagement's name,
but row security lets only the engagement lead read either, and many other policies
treat "the engagement row is visible" as "the caller leads it". Widening those reads
would hand reviewers lead powers, so no tenant policy changes here.

Instead `sentinel.approval_context(approval)` is a read-only definer function. It
returns the context only for an approval the caller could read anyway: same
organization, and the caller requested it or is a reviewer there (the rule of the
`read_approval` policy). It runs as the owner, which gets read-only policies on the
two tables it reads.
"""

from alembic import op

revision = "0053_reviewer_approval_context"
down_revision = "0052_budget_reservations"
branch_labels = None
depends_on = None

CONTEXT = """
CREATE FUNCTION sentinel.approval_context(p_approval uuid)
RETURNS TABLE (
    engagement_name text, scope_revision integer, scope_status text, scope_rules jsonb,
    scope_starts_at timestamptz, scope_expires_at timestamptz
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog
AS $body$
    SELECT e.name, s.revision, s.status, s.rules, s.starts_at, s.expires_at
    FROM sentinel.approvals AS a
    JOIN sentinel.scope_revisions AS s
      ON s.id = a.scope_revision_id AND s.org_id = a.org_id
    JOIN sentinel.engagements AS e
      ON e.id = a.engagement_id AND e.org_id = a.org_id
    WHERE a.id = p_approval
      AND a.org_id = NULLIF(current_setting('sentinel.org_id', true), '')::uuid
      AND (
        a.requested_by = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
        OR EXISTS (
            SELECT 1 FROM sentinel.memberships AS m
            WHERE m.org_id = a.org_id
              AND m.user_id = NULLIF(current_setting('sentinel.user_id', true), '')::uuid
              AND m.role = 'reviewer'
        )
      )
$body$
"""


def upgrade() -> None:
    for table in ("approvals", "scope_revisions"):
        op.execute(
            f"CREATE POLICY approval_context_function ON sentinel.{table} "
            "FOR SELECT TO CURRENT_USER USING (true)"
        )
    op.execute(CONTEXT)
    op.execute("REVOKE ALL ON FUNCTION sentinel.approval_context(uuid) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.approval_context(uuid) TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.approval_context(uuid)")
    for table in ("approvals", "scope_revisions"):
        op.execute(f"DROP POLICY approval_context_function ON sentinel.{table}")
