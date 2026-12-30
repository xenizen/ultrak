"""The MCP server at /mcp: Claude's tools go through the same REST rules as people."""

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app import auth
from app.config import get_settings
from app.db import SessionLocal
from app.models import ApiToken, Card, ChangeSource, TokenScope

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def clean() -> Iterator[None]:
    yield
    with SessionLocal() as s:
        s.execute(delete(Card))
        s.execute(delete(ApiToken))
        s.commit()


class Mcp:
    def __init__(self, client: TestClient, token: str | None = None) -> None:
        self.client = client
        self.headers = dict(HEADERS)
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        init = self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        )
        self.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        self.instructions = init.get("instructions", "")

    def rpc(self, method: str, params: dict | None = None) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            body["params"] = params
        response = self.client.post("/mcp", json=body, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def call(self, tool: str, **arguments) -> tuple[bool, Any]:
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        if result.get("isError"):
            return False, result["content"][0]["text"]
        if "structuredContent" in result:
            content = result["structuredContent"]
            return True, content.get("result", content)
        return True, json.loads(result["content"][0]["text"])

    def ok(self, tool: str, **arguments) -> Any:
        ok, value = self.call(tool, **arguments)
        assert ok, value
        return value


def test_tools_are_listed_with_hints(client: TestClient) -> None:
    mcp = Mcp(client)
    tools = {t["name"]: t for t in mcp.rpc("tools/list")["tools"]}
    assert set(tools) == {
        "board_summary",
        "get_board",
        "search_cards",
        "get_card",
        "list_risks",
        "recent_activity",
        "create_card",
        "update_card",
        "move_card",
        "add_comment",
        "set_blocked",
        "delete_card",
    }
    assert tools["get_board"]["annotations"]["readOnlyHint"] is True
    assert tools["delete_card"]["annotations"]["destructiveHint"] is True
    assert "risk" in mcp.instructions


def test_claude_works_a_card_through_the_rules(client: TestClient) -> None:
    mcp = Mcp(client)
    card = mcp.ok("create_card", title="Write the MCP docs", hero="Claude", when_days=2)
    assert card["source"] == "claude"
    key = card["key"]

    ok, error = mcp.call("move_card", card=key, column="working", lane="risk")
    assert not ok and "risk_reason_required" in error

    moved = mcp.ok("move_card", card=key, column="working", lane="risk", reason="Waiting on API")
    assert moved["lane"] == "risk"
    assert [r["key"] for r in mcp.ok("list_risks")] == [key]

    ok, error = mcp.call("update_card", card=key, version=1, title="Stale")
    assert not ok and "version_conflict" in error
    updated = mcp.ok("update_card", card=key, version=moved["version"], why="So Claude can help")
    assert updated["why"] == "So Claude can help"

    mcp.ok("set_blocked", card=key, blocked=True, note="Needs a token")
    detail = mcp.ok("get_card", card=key)
    assert detail["blocked"] is True
    assert detail["comments"][0]["body"] == "Needs a token"
    assert detail["comments"][0]["source"] == "claude"
    assert detail["moves"][0]["actor"] == "Claude"

    assert [c["key"] for c in mcp.ok("search_cards", q="mcp docs")] == [key]
    assert mcp.ok("board_summary")["total"] == 1
    assert any(i["type"] == "risk_marked" for i in mcp.ok("recent_activity"))
    assert mcp.ok("delete_card", card=key) == f"Deleted {key}."


@pytest.fixture
def auth_on() -> Iterator[None]:
    settings = get_settings()
    saved = settings.auth
    settings.auth = "on"
    yield
    settings.auth = saved


def make_token(scopes) -> str:
    with SessionLocal() as s:
        _, token = auth.create_token(
            s, name="Claude", scopes=scopes, source=ChangeSource.claude, expires_in_days=None
        )
    return token


@pytest.mark.usefixtures("auth_on")
def test_token_scopes_reach_the_tools(client: TestClient) -> None:
    mcp = Mcp(client, make_token([TokenScope.read, TokenScope.write]))
    card = mcp.ok("create_card", title="Scoped")
    ok, error = mcp.call("delete_card", card=card["key"])
    assert not ok and "insufficient_scope" in error

    reader = Mcp(client, make_token([TokenScope.read]))
    assert reader.ok("get_card", card=card["key"])["title"] == "Scoped"
    ok, error = reader.call("add_comment", card=card["key"], body="no")
    assert not ok and "insufficient_scope" in error


@pytest.mark.usefixtures("auth_on")
def test_bad_token_gets_401(client: TestClient) -> None:
    response = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={**HEADERS, "Authorization": "Bearer uk_wrong"},
    )
    assert response.status_code == 401
