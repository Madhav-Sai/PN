"""Separate database roles and enforce transaction-scoped row isolation."""

from alembic import op

revision = "0004_tenant_rls"
down_revision = "0003_auth_sessions"
branch_labels = None
depends_on = None

ACTOR = "NULLIF(current_setting('sentinel.user_id', true), '')::uuid"
TENANT = "NULLIF(current_setting('sentinel.org_id', true), '')::uuid"
OWNER = f"sentinel.owns_organization({TENANT})"
TABLES = ("organizations", "memberships", "users", "login_attempts", "auth_sessions")
POLICIES = {
    "organizations": ("organization_read",),
    "memberships": ("membership_read",),
    "users": ("user_tenant_read", "user_auth_read"),
    "login_attempts": ("login_attempt_auth",),
    "auth_sessions": ("session_auth",),
}


def upgrade() -> None:
    op.execute("GRANT USAGE ON SCHEMA sentinel TO sentinel_runtime, sentinel_auth")
    op.execute(
        "GRANT SELECT ON sentinel.organizations, sentinel.memberships, sentinel.users TO sentinel_runtime"
    )
    op.execute("GRANT SELECT ON sentinel.users TO sentinel_auth")
    op.execute(
        "GRANT SELECT, INSERT, DELETE ON sentinel.login_attempts, sentinel.auth_sessions TO sentinel_auth"
    )

    for table in TABLES:
        op.execute(f"ALTER TABLE sentinel.{table} ENABLE ROW LEVEL SECURITY")
        if table != "memberships":
            op.execute(f"ALTER TABLE sentinel.{table} FORCE ROW LEVEL SECURITY")

    # Inspect the caller's own membership without recursively applying membership_read.
    op.execute(f"""
        CREATE FUNCTION sentinel.owns_organization(target uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path TO pg_catalog
        AS $body$
            SELECT EXISTS (
                SELECT 1 FROM sentinel.memberships AS membership
                WHERE membership.org_id = target AND membership.user_id = {ACTOR}
                  AND membership.role = 'owner'
            )
        $body$
    """)
    op.execute("REVOKE ALL ON FUNCTION sentinel.owns_organization(uuid) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION sentinel.owns_organization(uuid) TO sentinel_runtime"
    )

    op.execute(f"""
        CREATE POLICY membership_read ON sentinel.memberships FOR SELECT TO sentinel_runtime
        USING (
            (user_id = {ACTOR} AND ({TENANT} IS NULL OR org_id = {TENANT}))
            OR (org_id = {TENANT} AND {OWNER})
        )
    """)
    op.execute(f"""
        CREATE POLICY organization_read ON sentinel.organizations FOR SELECT TO sentinel_runtime
        USING (
            status = 'active'
            AND ({TENANT} IS NULL OR id = {TENANT})
            AND EXISTS (
                SELECT 1 FROM sentinel.memberships AS membership
                WHERE membership.org_id = organizations.id AND membership.user_id = {ACTOR}
            )
        )
    """)
    op.execute(f"""
        CREATE POLICY user_tenant_read ON sentinel.users FOR SELECT TO sentinel_runtime
        USING (
            id = {ACTOR}
            OR ({OWNER} AND EXISTS (
                SELECT 1 FROM sentinel.memberships AS membership
                WHERE membership.org_id = {TENANT} AND membership.user_id = users.id
            ))
        )
    """)
    op.execute(
        "CREATE POLICY user_auth_read ON sentinel.users FOR SELECT TO sentinel_auth USING (true)"
    )
    op.execute(
        "CREATE POLICY login_attempt_auth ON sentinel.login_attempts TO sentinel_auth USING (true) WITH CHECK (true)"
    )
    op.execute(
        "CREATE POLICY session_auth ON sentinel.auth_sessions TO sentinel_auth USING (true) WITH CHECK (true)"
    )


def downgrade() -> None:
    for table, policies in POLICIES.items():
        for policy in policies:
            op.execute(f"DROP POLICY {policy} ON sentinel.{table}")
        op.execute(f"ALTER TABLE sentinel.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE sentinel.{table} DISABLE ROW LEVEL SECURITY")

    op.execute("DROP FUNCTION sentinel.owns_organization(uuid)")

    op.execute(
        "REVOKE SELECT, INSERT, DELETE ON sentinel.login_attempts, sentinel.auth_sessions FROM sentinel_auth"
    )
    op.execute("REVOKE SELECT ON sentinel.users FROM sentinel_auth")
    op.execute(
        "REVOKE SELECT ON sentinel.organizations, sentinel.memberships, sentinel.users FROM sentinel_runtime"
    )
    op.execute("REVOKE USAGE ON SCHEMA sentinel FROM sentinel_runtime, sentinel_auth")
