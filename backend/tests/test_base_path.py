"""BASE_PATH: the board served under a sub-path, such as /ultrak."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings


@pytest.fixture
def base_path() -> Iterator[None]:
    settings = get_settings()
    saved = settings.base_path
    settings.base_path = "/ultrak"
    yield
    settings.base_path = saved


def test_base_path_is_normalised() -> None:
    assert Settings(base_path="ultrak/").base_path == "/ultrak"
    assert Settings(base_path="/").base_path == ""


@pytest.mark.usefixtures("base_path")
def test_api_and_mcp_answer_under_the_sub_path(client: TestClient) -> None:
    assert client.get("/ultrak/api/health").json()["status"] == "ok"
    assert client.get("/ultrak/api/board").json()["name"] == "UltraK"
    # A proxy that strips the prefix itself works too.
    assert client.get("/api/health").status_code == 200
    mcp = client.post(
        "/ultrak/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        },
        headers={"Accept": "application/json, text/event-stream"},
    )
    assert mcp.json()["result"]["serverInfo"]["name"] == "ultrak"
    docs = client.get("/ultrak/docs").text
    assert "/ultrak/openapi.json" in docs


@pytest.mark.usefixtures("base_path")
def test_bare_sub_path_redirects_to_trailing_slash(client: TestClient) -> None:
    response = client.get("/ultrak", follow_redirects=False)
    assert response.status_code == 308
    assert response.headers["location"] == "/ultrak/"


def test_cookie_path_follows_the_base_path(client: TestClient, base_path) -> None:
    settings = get_settings()
    saved = (settings.auth, settings.board_password, settings.cookie_secure)
    settings.auth, settings.board_password, settings.cookie_secure = "on", "pw", False
    try:
        response = client.post("/ultrak/api/auth/sign-in", json={"password": "pw"})
        assert response.status_code == 204
        assert "Path=/ultrak" in response.headers["set-cookie"]
    finally:
        settings.auth, settings.board_password, settings.cookie_secure = saved


@pytest.mark.usefixtures("base_path")
def test_empty_path_from_a_stripping_proxy_redirects(client: TestClient) -> None:
    from app.base_path import BasePathMiddleware

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request"}

    import asyncio

    asyncio.run(
        BasePathMiddleware(None)(  # type: ignore[arg-type]
            {"type": "http", "path": "", "root_path": "/ultrak", "query_string": b""},
            receive,
            send,
        )
    )
    assert sent[0]["status"] == 308
    assert dict(sent[0]["headers"])[b"location"] == b"/ultrak/"
