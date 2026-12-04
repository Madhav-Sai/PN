"""H-01: with the database down the API fails closed and says why."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from apps.api.main import create_app
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore

ISSUER = "https://id.example.test"


def unreachable_app():
    # Nothing listens on port 1: every connection attempt fails at once.
    engine = create_engine(
        "postgresql+psycopg://nobody:nothing@127.0.0.1:1/none",
        connect_args={"connect_timeout": 2},
    )
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="degraded-test",
        client_secret="degraded-test-secret-not-real",
        public_origin="https://sentinel.example.test",
    )
    return create_app(OIDCClient(settings), AuthStore(engine), engine)


def test_requests_fail_closed_with_a_clear_503_when_the_database_is_down():
    client = TestClient(unreachable_app(), raise_server_exceptions=False)
    client.cookies.set("__Host-pn-session", "x" * 43)
    response = client.get(
        "/v1/engagements",
        headers={"X-Organization-ID": "00000000-0000-4000-8000-000000000001"},
    )
    assert response.status_code == 503
    assert response.json() == {
        "detail": "database unavailable",
        "code": "database_unavailable",
    }
    assert response.headers["retry-after"] == "5"
    assert "127.0.0.1" not in response.text and "nobody" not in response.text


def test_readiness_reports_the_database_while_liveness_stays_up():
    client = TestClient(unreachable_app(), raise_server_exceptions=False)
    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json() == {"status": "unavailable", "database": "unreachable"}


def test_a_serialization_conflict_is_a_retry_not_an_outage():
    """Review H-01: 40001/40P01 also raise OperationalError; they mean "try again"."""
    from fastapi import FastAPI
    from sqlalchemy.exc import OperationalError

    import apps.api.main as main

    app = unreachable_app()

    class Conflict(Exception):
        sqlstate = "40001"

    @app.get("/conflict")
    def conflict() -> None:
        raise OperationalError("SELECT 1", {}, Conflict())

    response = TestClient(app, raise_server_exceptions=False).get("/conflict")
    assert response.status_code == 409
    assert response.json()["code"] == "retry"
    assert isinstance(app, FastAPI) and "40P01" in main.RETRYABLE_SQLSTATES
