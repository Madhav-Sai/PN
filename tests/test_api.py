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
