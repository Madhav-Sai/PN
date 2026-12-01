import secrets
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import create_engine, insert, select, text, update
from sqlalchemy.exc import ProgrammingError

from apps.api.auth import SESSION_COOKIE
from apps.api.main import create_app
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database.connection import database_url
from packages.database.models import Membership, Organization, User
from packages.database.roles import restricted_engine
from packages.database.tenant import OrganizationUnavailable, tenant_transaction
from packages.domain.identity import MembershipRole, OrganizationStatus

ORIGIN = "https://sentinel.example.test"
ISSUER = "https://identity.example.test"


def role_engine(admin, group, username):
    password = secrets.token_urlsafe(32)
    with (
        admin.begin() as connection,
        connection.connection.driver_connection.cursor() as cursor,
    ):
        cursor.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                sql.Identifier(username), sql.Literal(password), sql.Identifier(group)
            )
        )
    return restricted_engine(admin.url.set(username=username, password=password), group)


@pytest.fixture(scope="module")
def organizations():
    url = database_url()
    assert url.database == "pn_test"
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    admin = create_engine(url, hide_parameters=True)
    runtime = role_engine(admin, "sentinel_runtime", "pn_test_api")
    auth = role_engine(admin, "sentinel_auth", "pn_test_identity")
    try:
        with admin.begin() as connection:
            org, unrelated = [
                connection.scalar(
                    insert(Organization).values(name=name).returning(Organization.id)
                )
                for name in ["Synthetic organization", "Unrelated organization"]
            ]
            people = {}
            for role in MembershipRole:
                member = connection.scalar(
                    insert(User)
                    .values(
                        oidc_issuer=ISSUER,
                        oidc_subject=role.value,
                        display_name=f"{role.value} user",
                    )
                    .returning(User.id)
                )
                people[role.value] = member
                connection.execute(
                    insert(Membership).values(org_id=org, user_id=member, role=role)
                )
            foreign = connection.scalar(
                insert(User)
                .values(
                    oidc_issuer=ISSUER,
                    oidc_subject="foreign-owner",
                    display_name="Foreign owner",
                )
                .returning(User.id)
            )
            connection.execute(
                insert(Membership).values(
                    org_id=unrelated, user_id=foreign, role=MembershipRole.OWNER
                )
            )
        yield SimpleNamespace(
            admin=admin,
            runtime=runtime,
            auth=auth,
            store=AuthStore(auth),
            org=org,
            unrelated=unrelated,
            people=people,
            foreign=foreign,
        )
    finally:
        auth.dispose()
        runtime.dispose()
        admin.dispose()
        command.downgrade(config, "base")


@pytest.fixture
def client(organizations):
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    app = create_app(OIDCClient(settings), organizations.store, organizations.runtime)
    with TestClient(app, base_url=ORIGIN) as client:
        yield client


@pytest.mark.parametrize(
    ("role", "details", "roster"),
    [
        ("owner", 200, 200),
        ("lead", 200, 403),
        ("analyst", 200, 403),
        ("reviewer", 200, 403),
        ("client", 403, 403),
    ],
)
def test_role_limits_on_real_routes(client, organizations, role, details, roster):
    token, _ = organizations.store.create_session(ISSUER, role)
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")

    path = f"/v1/organizations/{organizations.org}"
    details_response = client.get(path)
    roster_response = client.get(path + "/members")
    assert details_response.status_code == details
    assert roster_response.status_code == roster
    if details == 200:
        assert details_response.json()["role"] == role
    if roster == 200:
        assert {member["role"] for member in roster_response.json()} == set(
            MembershipRole
        )
        first = client.get(path + "/members", params={"limit": 1}).json()[0]
        rest = client.get(path + "/members", params={"after": first["id"]}).json()
        assert len(rest) == 4
        assert first["id"] not in {member["id"] for member in rest}

    outside = f"/v1/organizations/{organizations.unrelated}"
    assert client.get(outside).status_code == 404
    assert client.get(outside + "/members").status_code == 404


def test_anonymous_unknown_and_disabled_organizations(client, organizations):
    path = f"/v1/organizations/{organizations.org}"
    assert client.get(path).status_code == 401

    token, _ = organizations.store.create_session(ISSUER, "owner")
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    assert client.get(f"/v1/organizations/{uuid4()}").status_code == 404
    assert client.get("/v1/organizations/not-a-uuid").status_code == 422

    with organizations.admin.begin() as connection:
        disabled = connection.scalar(
            insert(Organization)
            .values(name="Disabled organization", status=OrganizationStatus.DISABLED)
            .returning(Organization.id)
        )
        connection.execute(
            insert(Membership).values(
                org_id=disabled,
                user_id=organizations.people["owner"],
                role=MembershipRole.OWNER,
            )
        )
    assert client.get(f"/v1/organizations/{disabled}").status_code == 404


def test_runtime_isolates_both_tenants_and_clears_pooled_context(organizations):
    runtime = organizations.runtime
    actor = organizations.people["owner"]
    with pytest.raises(OrganizationUnavailable):
        with tenant_transaction(runtime, actor, organizations.unrelated):
            pytest.fail("cross-tenant transaction accepted")

    with tenant_transaction(runtime, actor, organizations.org) as (connection, _):
        assert connection.scalar(text("SELECT current_user")) == "pn_test_api"
        assert connection.scalars(select(Organization.id)).all() == [organizations.org]
        assert set(connection.scalars(select(User.id))) == set(
            organizations.people.values()
        )
        assert set(connection.scalars(select(Membership.org_id))) == {organizations.org}
        with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
            connection.execute(
                update(Organization)
                .where(Organization.id == organizations.unrelated)
                .values(name="Unauthorized")
            )
        assert denied.value.orig.sqlstate == "42501"
        connection.execute(
            text("SELECT set_config('sentinel.org_id', :org, true)"),
            {"org": str(organizations.unrelated)},
        )
        assert connection.scalars(select(Organization.id)).all() == []
        assert connection.scalars(select(Membership.org_id)).all() == []

    with runtime.connect() as connection:
        assert connection.scalars(select(Organization.id)).all() == []
        assert connection.scalars(select(User.id)).all() == []

    with tenant_transaction(
        runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert connection.scalars(select(Organization.id)).all() == [
            organizations.unrelated
        ]
        assert connection.scalars(select(User.id)).all() == [organizations.foreign]


def test_role_pools_reject_privileged_and_wrong_logins(organizations):
    unsafe = restricted_engine(organizations.admin.url, "sentinel_runtime")
    wrong = restricted_engine(organizations.auth.url, "sentinel_runtime")
    try:
        for engine in (unsafe, wrong):
            with pytest.raises(RuntimeError, match="unsafe PostgreSQL connection role"):
                with engine.connect():
                    pytest.fail("unsafe database role accepted")
    finally:
        unsafe.dispose()
        wrong.dispose()

    with (
        organizations.auth.connect() as connection,
        pytest.raises(ProgrammingError) as denied,
    ):
        connection.execute(select(Organization.id))
    assert denied.value.orig.sqlstate == "42501"
