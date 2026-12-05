"""Refuse list requests for another organization's parent object (Q-04).

Seven list endpoints answered an empty list for a parent identifier the caller
cannot see (another tenant's engagement, finding, snapshot or release). Nothing
leaked, but a foreign identifier was accepted. Reviewers cannot read every parent
table directly, so `sentinel.object_in_tenant(kind, id)` answers one question for
any member: does an object of this kind exist in the caller's current
organization. It reveals nothing about other organizations.
"""

from alembic import op

revision = "0075_object_in_tenant"
down_revision = "0074_evidence_locator"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
KINDS = {
    "engagement": "engagements",
    "finding": "findings",
    "snapshot": "report_snapshots",
    "release": "report_releases",
}
CASES = "\n".join(
    f"        WHEN '{kind}' THEN EXISTS (SELECT 1 FROM sentinel.{table} AS o "
    f"WHERE o.id = p_id AND o.org_id = {TENANT})"
    for kind, table in KINDS.items()
)
FUNCTION = f"""
CREATE FUNCTION sentinel.object_in_tenant(p_kind text, p_id uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog AS $$
    SELECT EXISTS (
        SELECT 1 FROM sentinel.memberships AS m
        WHERE m.org_id = {TENANT} AND m.user_id = {ACTOR}
    ) AND COALESCE(CASE p_kind
{CASES}
    END, false)
$$;
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute(
        "REVOKE ALL ON FUNCTION sentinel.object_in_tenant(text, uuid) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.object_in_tenant(text, uuid) "
        "TO sentinel_runtime"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION sentinel.object_in_tenant(text, uuid)")
