from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, update

from apps.api.auth import SESSION_COOKIE
from apps.api.main import create_app
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database.connection import database_url
from packages.database.models import Membership, Organization, User
from packages.domain.identity import MembershipRole, OrganizationStatus

ORIGIN = "https://sentinel.example.test"
ISSUER = "https://identity.example.test"


@pytest.fixture(scope="module")
def organizations():
    url = database_url()
    assert url.database == "pn_test"
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            org_ids = [
                connection.scalar(
                    insert(Organization).values(name=name).returning(Organization.id)
                )
                for name in ["Synthetic organization", "Unrelated organization"]
            ]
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
                connection.execute(
                    insert(Membership).values(
                        org_id=org_ids[0], user_id=member, role=role
                    )
                )
        yield AuthStore(engine), org_ids
    finally:
        engine.dispose()
        command.downgrade(config, "base")


@pytest.fixture
def client(organizations):
    store, _ = organizations
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    with TestClient(create_app(OIDCClient(settings), store), base_url=ORIGIN) as client:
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
    store, (org, unrelated) = organizations
    token, _ = store.create_session(ISSUER, role)
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")

    path = f"/v1/organizations/{org}"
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

    assert client.get(f"/v1/organizations/{unrelated}").status_code == 404
    assert client.get(f"/v1/organizations/{unrelated}/members").status_code == 404


def test_anonymous_unknown_and_disabled_organizations(client, organizations):
    store, (org, _) = organizations
    path = f"/v1/organizations/{org}"
    assert client.get(path).status_code == 401

    token, _ = store.create_session(ISSUER, "owner")
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    assert client.get(f"/v1/organizations/{uuid4()}").status_code == 404
    assert client.get("/v1/organizations/not-a-uuid").status_code == 422

    with store.engine.begin() as connection:
        connection.execute(
            update(Organization)
            .where(Organization.id == org)
            .values(status=OrganizationStatus.DISABLED)
        )
    assert client.get(path).status_code == 404
