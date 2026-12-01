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
