from fastapi.testclient import TestClient

from apps.api.main import app


def test_liveness_contract():
    with TestClient(app) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_undefined_routes_return_404():
    with TestClient(app) as client:
        response = client.get("/unimplemented")
    assert response.status_code == 404


def test_unconfigured_api_has_no_login_bypass():
    from apps.api.main import create_app

    with TestClient(create_app()) as client:
        assert client.get("/v1/auth/login").status_code == 404
        assert client.get("/v1/me").status_code == 404


def test_http_request_log_only_emits_allowlisted_fields(caplog):
    from json import loads
    from logging import INFO

    from apps.api.correlation import REQUEST_LOG

    with caplog.at_level(INFO, logger=REQUEST_LOG.name), TestClient(app) as client:
        response = client.post(
            "/private-path-marker?code=private-query-marker",
            headers={"authorization": "Bearer private-header-marker"},
            content="private-body-marker",
        )
    (record,) = [entry for entry in caplog.records if entry.name == REQUEST_LOG.name]
    logged = loads(record.getMessage())
    assert set(logged) == {"event", "correlation_id", "status", "duration_ms"}
    assert logged["event"] == "api.request"
    assert logged["correlation_id"] == response.headers["x-correlation-id"]
    assert logged["status"] == response.status_code == 404
    assert logged["duration_ms"] >= 0
    assert "private-" not in record.getMessage()
