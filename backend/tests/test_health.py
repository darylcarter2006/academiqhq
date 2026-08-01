from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_health_ok():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_security_headers():
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_health_rejects_oversized_body():
    oversized_body = b"x" * (32_768 + 1)
    response = client.post(
        "/api/health",
        content=oversized_body,
        headers={"Content-Length": str(len(oversized_body))},
    )
    assert response.status_code == 413
