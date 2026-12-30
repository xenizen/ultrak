from fastapi.testclient import TestClient

from app.db import get_session
from app.main import app


def test_health_reports_ok(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_unreachable_database(client: TestClient) -> None:
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise ConnectionError("database is down")

    app.dependency_overrides[get_session] = lambda: BrokenSession()
    try:
        response = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["database"] == "unreachable"


def test_openapi_docs_are_published(client: TestClient) -> None:
    assert client.get("/openapi.json").status_code == 200


def test_api_and_mcp_responses_are_never_cached(client: TestClient) -> None:
    for path in ("/api/health", "/api/auth/status", "/api/board"):
        response = client.get(path)
        assert response.headers["cache-control"] == "no-store, private", path
    mcp = client.post("/mcp", json={})
    assert mcp.headers["cache-control"] == "no-store, private"
