"""Sign-in, API tokens and scopes, with AUTH=on."""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app import auth, clock
from app.config import get_settings
from app.db import SessionLocal
from app.models import ApiToken, Card, ChangeSource, TokenScope

PASSWORD = "correct horse battery staple"
WEB = {"X-UltraK-Source": "web", "X-UltraK-Actor": "Enoch"}


@pytest.fixture(autouse=True)
def auth_on() -> Iterator[None]:
    settings = get_settings()
    saved = (settings.auth, settings.board_password, settings.cookie_secure)
    settings.auth, settings.board_password, settings.cookie_secure = "on", PASSWORD, False
    auth.reset_sign_in_failures()
    yield
    settings.auth, settings.board_password, settings.cookie_secure = saved
    auth.reset_sign_in_failures()
    with SessionLocal() as s:
        s.execute(delete(Card))
        s.execute(delete(ApiToken))
        s.commit()


def make_token(
    scopes=(TokenScope.read, TokenScope.write),
    source=ChangeSource.claude,
    name="Claude",
    expires_in_days: int | None = 90,
) -> tuple[ApiToken, str]:
    with SessionLocal() as s:
        return auth.create_token(
            s, name=name, scopes=list(scopes), source=source, expires_in_days=expires_in_days
        )


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def sign_in(client: TestClient, password: str = PASSWORD):
    return client.post("/api/auth/sign-in", json={"password": password})


# ---------- the door is shut ----------


def test_api_needs_credentials(client: TestClient) -> None:
    for method, path in [
        ("GET", "/api/board"),
        ("GET", "/api/cards"),
        ("GET", "/api/board/summary"),
        ("GET", "/api/activity"),
        ("POST", "/api/cards"),
        ("GET", "/api/tokens"),
    ]:
        response = client.request(method, path, json={"title": "x"})
        assert response.status_code == 401, (method, path)
        assert response.json()["code"] == "not_authenticated"
        assert response.headers["www-authenticate"] == "Bearer"


def test_health_and_status_stay_open(client: TestClient) -> None:
    assert client.get("/api/health").status_code == 200
    status = client.get("/api/auth/status").json()
    assert status == {
        "auth": "on",
        "signed_in": False,
        "via": None,
        "scopes": [],
        "can_manage_tokens": False,
        "password_set": True,
    }


# ---------- web sign-in ----------


def test_sign_in_with_password_opens_the_board(client: TestClient) -> None:
    assert sign_in(client).status_code == 204
    assert client.get("/api/board").status_code == 200
    created = client.post("/api/cards", json={"title": "Signed in"}, headers=WEB)
    assert created.status_code == 201
    assert created.json()["source"] == "web"
    status = client.get("/api/auth/status").json()
    assert status["signed_in"] and status["via"] == "session" and status["can_manage_tokens"]


def test_wrong_password_is_refused_and_rate_limited(client: TestClient) -> None:
    for _ in range(auth.MAX_FAILED_SIGN_INS):
        response = sign_in(client, "nope")
        assert response.status_code == 401
        assert response.json()["code"] == "wrong_password"
    locked = sign_in(client)
    assert locked.status_code == 429
    assert locked.json()["code"] == "too_many_attempts"


def test_sign_out_ends_the_session(client: TestClient) -> None:
    sign_in(client)
    assert client.post("/api/auth/sign-out").status_code == 204
    assert client.get("/api/board").status_code == 401


def test_changing_the_password_signs_everyone_out(client: TestClient) -> None:
    sign_in(client)
    get_settings().board_password = "a new password"
    assert client.get("/api/board").status_code == 401


def test_session_writes_need_the_source_header(client: TestClient) -> None:
    sign_in(client)
    response = client.post("/api/cards", json={"title": "Forged"})
    assert response.status_code == 403
    assert response.json()["code"] == "missing_source_header"


def test_tampered_or_expired_cookie_is_refused(client: TestClient) -> None:
    value, expires = auth.make_session_cookie()
    assert auth.session_cookie_valid(value)
    assert not auth.session_cookie_valid(f"{expires + 100}.{value.split('.')[1]}")
    assert not auth.session_cookie_valid(value, now=expires + 1)
    assert not auth.session_cookie_valid("garbage")


def test_no_password_means_no_web_sign_in(client: TestClient) -> None:
    get_settings().board_password = ""
    response = sign_in(client, "")
    assert response.status_code == 403
    assert response.json()["code"] == "sign_in_disabled"


# ---------- tokens ----------


def test_token_reads_and_writes_as_claude(client: TestClient) -> None:
    _, token = make_token()
    assert client.get("/api/board", headers=bearer(token)).status_code == 200
    # Even if a client claims to be the web app, a Claude token records claude.
    created = client.post(
        "/api/cards",
        json={"title": "From Claude"},
        headers={**bearer(token), "X-UltraK-Source": "web"},
    ).json()
    assert created["source"] == "claude"
    moved = client.post(
        f"/api/cards/{created['key']}/move",
        json={"column": "working", "lane": "on_track"},
        headers=bearer(token),
    )
    assert moved.status_code == 200
    detail = client.get(f"/api/cards/{created['id']}", headers=bearer(token)).json()
    assert detail["moves"][0]["source"] == "claude"
    assert detail["moves"][0]["actor"] == "Claude"


def test_scopes_are_enforced(client: TestClient) -> None:
    _, read_only = make_token(scopes=[TokenScope.read])
    assert client.get("/api/cards", headers=bearer(read_only)).status_code == 200
    refused = client.post("/api/cards", json={"title": "x"}, headers=bearer(read_only))
    assert refused.status_code == 403
    assert refused.json() | {"message": ""} == {
        "code": "insufficient_scope",
        "message": "",
        "needed_scope": "write",
    }

    _, writer = make_token()
    card = client.post("/api/cards", json={"title": "Keep me"}, headers=bearer(writer)).json()
    no_delete = client.delete(f"/api/cards/{card['id']}", headers=bearer(writer))
    assert no_delete.status_code == 403
    assert no_delete.json()["needed_scope"] == "delete"

    _, deleter = make_token(scopes=list(TokenScope))
    assert client.delete(f"/api/cards/{card['id']}", headers=bearer(deleter)).status_code == 204


def test_revoked_expired_and_unknown_tokens_are_refused(client: TestClient) -> None:
    row, token = make_token()
    sign_in(client)
    assert client.delete(f"/api/tokens/{row.id}", headers=WEB).status_code == 204
    client.cookies.clear()
    assert client.get("/api/board", headers=bearer(token)).status_code == 401

    _, short = make_token(expires_in_days=1)
    clock.set_now(clock.now() + timedelta(days=2))
    try:
        assert client.get("/api/board", headers=bearer(short)).status_code == 401
    finally:
        clock.set_now(None)

    assert client.get("/api/board", headers=bearer("uk_not-a-real-token")).status_code == 401
    assert client.get("/api/board", headers=bearer("something-else")).status_code == 401


def test_tokens_are_managed_from_the_web_app_only(client: TestClient) -> None:
    _, token = make_token(scopes=list(TokenScope))
    refused = client.get("/api/tokens", headers=bearer(token))
    assert refused.status_code == 403

    sign_in(client)
    created = client.post(
        "/api/tokens", json={"name": "Claude Code", "scopes": ["read", "write"]}, headers=WEB
    )
    assert created.status_code == 201
    body = created.json()
    assert body["token"].startswith("uk_")
    assert body["prefix"] == body["token"][:7]
    assert body["source"] == "claude"
    assert body["expires_at"] is not None

    listed = client.get("/api/tokens").json()
    assert [t["name"] for t in listed] == ["Claude Code", "Claude"]
    assert all("token" not in t for t in listed)

    with SessionLocal() as s:
        stored = s.get(ApiToken, body["id"])
        assert stored is not None
        assert stored.token_hash == auth.hash_token(body["token"])
        assert body["token"] not in stored.token_hash


def test_token_records_last_use(client: TestClient) -> None:
    row, token = make_token()
    assert row.last_used_at is None
    client.get("/api/board", headers=bearer(token))
    with SessionLocal() as s:
        assert s.get(ApiToken, row.id).last_used_at is not None


# ---------- MCP ----------


def test_mcp_needs_a_token(client: TestClient) -> None:
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    sign_in(client)
    # A browser session is not enough: MCP clients use tokens.
    assert client.post("/mcp", json={}).status_code == 401
