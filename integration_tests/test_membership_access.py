import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import create_engine, delete, insert, select, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError

from apps.api.auth import SESSION_COOKIE
from apps.api.main import create_app
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database.connection import database_url
from packages.database.models import (
    Engagement,
    Membership,
    Organization,
    ScopeRevision,
    User,
)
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


def draft_session(client, organizations, role):
    token, csrf = organizations.store.create_session(ISSUER, role)
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    return {
        "X-Organization-ID": str(organizations.org),
        "Idempotency-Key": "synthetic-draft",
        "Origin": ORIGIN,
        "X-CSRF-Token": csrf,
    }


def test_draft_is_inert_and_create_is_idempotent(client, organizations):
    headers = draft_session(client, organizations, "lead")
    draft_input = {"name": "Synthetic network review"}
    created = client.post("/v1/engagements", json=draft_input, headers=headers)
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["status"] == "draft"
    assert draft["version"] == 1
    assert draft["assessment_type"] == "network"
    route = created.headers["location"]
    assert client.get(route, headers=headers).json() == draft

    repeated = client.post("/v1/engagements", json=draft_input, headers=headers)
    assert repeated.status_code == 201
    assert repeated.json() == draft
    conflict = client.post(
        "/v1/engagements", json={"name": "Different draft"}, headers=headers
    )
    assert conflict.status_code == 409
    assert client.post(route + "/runs", headers=headers).status_code == 404

    with tenant_transaction(
        organizations.runtime, organizations.people["lead"], organizations.org
    ) as (connection, _):
        assert (
            len(
                connection.scalars(
                    select(Engagement.id).where(
                        Engagement.idempotency_key == "synthetic-draft"
                    )
                ).all()
            )
            == 1
        )
        with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
            connection.execute(update(Engagement).values(status="active"))
        assert denied.value.orig.sqlstate == "42501"


def test_draft_rejects_role_csrf_tenant_and_status_input(client, organizations):
    draft_input = {"name": "Synthetic restricted draft"}
    analyst_headers = draft_session(client, organizations, "analyst")
    assert (
        client.post(
            "/v1/engagements", json=draft_input, headers=analyst_headers
        ).status_code
        == 403
    )

    lead_headers = draft_session(client, organizations, "lead")
    no_csrf = {
        name: value for name, value in lead_headers.items() if name != "X-CSRF-Token"
    }
    assert (
        client.post("/v1/engagements", json=draft_input, headers=no_csrf).status_code
        == 403
    )

    other_org = {**lead_headers, "X-Organization-ID": str(organizations.unrelated)}
    assert (
        client.post("/v1/engagements", json=draft_input, headers=other_org).status_code
        == 404
    )
    assert (
        client.post(
            "/v1/engagements",
            json={**draft_input, "status": "active"},
            headers=lead_headers,
        ).status_code
        == 422
    )


def test_scope_revisions_pin_rules_exclusions_expiry_and_approval_immutability(
    client, organizations
):
    headers = draft_session(client, organizations, "lead")
    created = client.post(
        "/v1/engagements",
        json={"name": "Synthetic scope parent"},
        headers={**headers, "Idempotency-Key": "scope-parent"},
    )
    assert created.status_code == 201
    route = created.headers["location"] + "/scope-revisions"
    scope_headers = {**headers, "Idempotency-Key": "synthetic-revision"}
    rules = {
        "authorization_reference": "SYNTHETIC-FIXTURE-ONLY",
        "emergency_contact": "Synthetic lead",
        "starts_at": "2027-01-01T01:00:00+01:00",
        "expires_at": "2027-01-02T00:00:00Z",
        "targets": ["192.0.2.0/24", "Review.Example.Test."],
        "exclusions": ["192.0.2.10"],
        "allowed_activities": ["fixture_import", "local_analysis"],
        "retention_days": 14,
    }
    initial = client.post(route, json=rules, headers=scope_headers)
    assert initial.status_code == 201, initial.text
    first = initial.json()
    assert first["status"] == "draft"
    assert first["revision"] == 1
    assert first["rules"]["targets"] == ["192.0.2.0/24", "review.example.test"]
    assert first["rules"]["exclusions"] == ["192.0.2.10"]
    assert first["rules"]["starts_at"] == "2027-01-01T00:00:00Z"
    assert first["rules"]["expires_at"] == rules["expires_at"]
    assert client.get(initial.headers["location"], headers=headers).json() == first

    equivalent = {**rules, "targets": list(reversed(rules["targets"]))}
    assert client.post(route, json=equivalent, headers=scope_headers).json() == first
    updated = {**rules, "exclusions": ["192.0.2.11"]}
    assert client.post(route, json=updated, headers=scope_headers).status_code == 409
    wrong_org = {**scope_headers, "X-Organization-ID": str(organizations.unrelated)}
    assert client.post(route, json=rules, headers=wrong_org).status_code == 404

    def next_revision(index):
        return client.post(
            route,
            json=updated,
            headers={**scope_headers, "Idempotency-Key": f"parallel-{index}"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        revisions = list(pool.map(next_revision, (1, 2)))
    assert [response.status_code for response in revisions] == [201, 201]
    assert {response.json()["revision"] for response in revisions} == {2, 3}
    assert {response.json()["rules_hash"] for response in revisions} != {
        first["rules_hash"]
    }

    invalid = {
        **rules,
        "targets": ["https://user:synthetic-private-value@review.example.test/"],
    }
    error = client.post(route, json=invalid, headers=scope_headers)
    assert error.status_code == 422
    assert "synthetic-private-value" not in error.text

    scope_id = UUID(first["id"])
    with organizations.admin.begin() as connection:
        # Seed an approved state to verify the database guard before the approval API exists.
        connection.execute(
            update(ScopeRevision)
            .where(ScopeRevision.id == scope_id)
            .values(
                status="approved",
                approved_by=organizations.people["lead"],
                approved_at=datetime.now(UTC),
            )
        )
        with pytest.raises(IntegrityError) as edit, connection.begin_nested():
            connection.execute(
                update(ScopeRevision)
                .where(ScopeRevision.id == scope_id)
                .values(rules={**first["rules"], "exclusions": []})
            )
        assert edit.value.orig.sqlstate == "23514"
        with pytest.raises(IntegrityError) as removal, connection.begin_nested():
            connection.execute(
                delete(ScopeRevision).where(ScopeRevision.id == scope_id)
            )
        assert removal.value.orig.sqlstate == "23514"
