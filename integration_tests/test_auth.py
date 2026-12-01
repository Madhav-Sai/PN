from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, update

from apps.api.auth import CSRF_COOKIE, LOGIN_COOKIE, SESSION_COOKIE
from apps.api.main import create_app
from packages.auth.oidc import OIDCClient, OIDCSettings, pkce_challenge
from packages.auth.store import AuthStore, digest
from packages.database.connection import database_url
from packages.database.models import AuthSession, LoginAttempt, User

ORIGIN = "https://sentinel.example.test"
ISSUER = "https://identity.example.test"
SUBJECT = "synthetic-subject"


class SyntheticProvider:
    def __init__(self):
        self.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public_key = jwt.algorithms.RSAAlgorithm.to_jwk(
            self.signer.public_key(), as_dict=True
        )
        self.public_key.update(kid="test-key", alg="RS256", use="sig")
        self.authorization = {}
        self.overrides = {}
        self.exchanges = 0

    def handle(self, request):
        if request.method == "GET":
            assert str(request.url) == ISSUER + "/keys"
            return httpx2.Response(200, json={"keys": [self.public_key]})

        assert str(request.url) == ISSUER + "/token"
        form = parse_qs(request.content.decode())
        assert form["code"] == ["synthetic-code"]
        assert form["grant_type"] == ["authorization_code"]
        assert form["redirect_uri"] == [ORIGIN + "/v1/auth/callback"]
        assert self.authorization["code_challenge_method"] == ["S256"]
        assert (
            pkce_challenge(form["code_verifier"][0])
            == self.authorization["code_challenge"][0]
        )
        assert request.headers["authorization"].startswith("Basic ")
        now = int(datetime.now(UTC).timestamp())
        claims = {
            "iss": ISSUER,
            "sub": SUBJECT,
            "aud": "synthetic-client",
            "nonce": self.authorization["nonce"][0],
            "iat": now,
            "exp": now + 60,
        }
        claims.update(self.overrides)
        self.exchanges += 1
        token = jwt.encode(
            claims, self.signer, algorithm="RS256", headers={"kid": "test-key"}
        )
        return httpx2.Response(200, json={"id_token": token})


@pytest.fixture(scope="module")
def engine():
    url = database_url()
    assert url.database == "pn_test"
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            connection.execute(
                insert(User).values(
                    oidc_issuer=ISSUER,
                    oidc_subject=SUBJECT,
                    display_name="Synthetic user",
                )
            )
        yield engine
    finally:
        engine.dispose()
        command.downgrade(config, "base")


@pytest.fixture
def browser(engine):
    provider = SyntheticProvider()
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    oidc = OIDCClient(settings, httpx2.MockTransport(provider.handle))
    with TestClient(
        create_app(oidc, AuthStore(engine)), base_url=ORIGIN, follow_redirects=False
    ) as client:
        yield client, provider


def begin_login(client, provider):
    response = client.get("/v1/auth/login")
    assert response.status_code == 307
    assert response.headers["cache-control"] == "no-store"
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    destination = urlsplit(response.headers["location"])
    assert destination.netloc == "identity.example.test"
    provider.authorization = parse_qs(destination.query)
    return provider.authorization["state"][0]


def finish_login(client, state):
    return client.get(
        "/v1/auth/callback", params={"code": "synthetic-code", "state": state}
    )


def test_login_csrf_and_logout_revoke_server_session(browser):
    client, provider = browser
    assert client.get("/v1/me").status_code == 401

    state = begin_login(client, provider)
    original_attempt = client.cookies[LOGIN_COOKIE]
    assert finish_login(client, "a" * 43).status_code == 400
    login = finish_login(client, state)
    assert login.status_code == 307
    session_header = next(
        header
        for header in login.headers.get_list("set-cookie")
        if header.startswith(SESSION_COOKIE)
    )
    assert "HttpOnly" in session_header
    assert "Secure" in session_header

    client.cookies.set(
        LOGIN_COOKIE, original_attempt, domain="sentinel.example.test", path="/"
    )
    assert finish_login(client, state).status_code == 400
    assert provider.exchanges == 1
    assert client.get("/v1/me").json()["display_name"] == "Synthetic user"

    csrf = client.cookies[CSRF_COOKIE]
    old_session = client.cookies[SESSION_COOKIE]
    assert client.post("/v1/auth/logout", headers={"Origin": ORIGIN}).status_code == 403
    assert (
        client.post(
            "/v1/auth/logout",
            headers={"Origin": ISSUER, "X-CSRF-Token": csrf},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/v1/auth/logout",
            headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        ).status_code
        == 204
    )
    client.cookies.set(
        SESSION_COOKIE, old_session, domain="sentinel.example.test", path="/"
    )
    assert client.get("/v1/me").status_code == 401


def test_expired_login_and_session_are_denied(browser, engine):
    client, provider = browser
    state = begin_login(client, provider)
    expired = datetime.now(UTC) - timedelta(seconds=1)
    with engine.begin() as connection:
        connection.execute(
            update(LoginAttempt)
            .where(LoginAttempt.token_hash == digest(client.cookies[LOGIN_COOKIE]))
            .values(expires_at=expired)
        )
    assert finish_login(client, state).status_code == 400
    assert provider.exchanges == 0

    state = begin_login(client, provider)
    assert finish_login(client, state).status_code == 307
    with engine.begin() as connection:
        connection.execute(
            update(AuthSession)
            .where(AuthSession.token_hash == digest(client.cookies[SESSION_COOKIE]))
            .values(expires_at=expired)
        )
    assert client.get("/v1/me").status_code == 401


@pytest.mark.parametrize(
    ("overrides", "status"),
    [
        ({"iss": "https://unexpected.example.test"}, 401),
        ({"aud": "another-client"}, 401),
        ({"nonce": "another-login"}, 401),
        ({"exp": 1}, 401),
        ({"aud": ["synthetic-client", "another-client"]}, 401),
        ({"sub": "unknown-user"}, 403),
    ],
)
def test_callbacks_reject_untrusted_identity_claims(browser, overrides, status):
    client, provider = browser
    provider.overrides = overrides
    state = begin_login(client, provider)
    assert finish_login(client, state).status_code == status
    assert client.get("/v1/me").status_code == 401


def test_callback_rejects_a_token_signed_by_a_different_key(browser):
    client, provider = browser
    provider.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    state = begin_login(client, provider)
    assert finish_login(client, state).status_code == 401
    assert client.get("/v1/me").status_code == 401
