"""Search, board summary, activity feed, and cards addressed by key."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db import SessionLocal
from app.models import Card
from tests.conftest import FakeClock

WEB = {"X-UltraK-Source": "web", "X-UltraK-Actor": "Enoch"}
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clean_cards() -> Iterator[None]:
    yield
    with SessionLocal() as s:
        s.execute(delete(Card))
        s.commit()


def create(client: TestClient, title: str, **fields) -> dict:
    response = client.post("/api/cards", json={"title": title, **fields}, headers=WEB)
    assert response.status_code == 201, response.text
    return response.json()


def move(client: TestClient, ref: str, column: str, lane: str = "on_track", **extra) -> dict:
    response = client.post(
        f"/api/cards/{ref}/move", json={"column": column, "lane": lane, **extra}, headers=WEB
    )
    assert response.status_code == 200, response.text
    return response.json()


def keys(cards: list[dict]) -> list[str]:
    return [c["key"] for c in cards]


def test_cards_can_be_addressed_by_key(client: TestClient) -> None:
    card = create(client, "By key")
    number = card["key"].removeprefix("UK-")
    for ref in (card["key"], card["key"].lower(), number, card["id"]):
        assert client.get(f"/api/cards/{ref}").json()["id"] == card["id"]
    moved = move(client, card["key"], "working")
    assert moved["column"] == "working"
    note = client.post(f"/api/cards/{card['key']}/comments", json={"body": "hi"}, headers=WEB)
    assert note.status_code == 201
    missing = client.get("/api/cards/UK-999999")
    assert missing.status_code == 404
    assert missing.json() == {"code": "card_not_found", "message": "No card UK-999999."}
    assert client.get("/api/cards/not-a-card").status_code == 404


def test_search_filters(client: TestClient, fake_clock: FakeClock) -> None:
    login = create(client, "Login page", hero="Enoch", why="People need to sign in")
    api = create(client, "Token API", hero="Claude", blocked=True)
    late = create(client, "Late work", hero="Enoch", when_days=1)
    move(client, late["key"], "working")
    move(client, api["key"], "reviewing")
    fake_clock.advance(days=2)

    assert keys(client.get("/api/cards").json()) == [login["key"], late["key"], api["key"]]
    assert keys(client.get("/api/cards", params={"q": "sign"}).json()) == [login["key"]]
    assert keys(client.get("/api/cards", params={"q": "token api"}).json()) == [api["key"]]
    assert keys(client.get("/api/cards", params={"q": api["key"]}).json()) == [api["key"]]
    assert keys(client.get("/api/cards", params={"hero": "enoch"}).json()) == [
        login["key"],
        late["key"],
    ]
    assert keys(client.get("/api/cards", params={"blocked": True}).json()) == [api["key"]]
    assert keys(client.get("/api/cards", params={"column": "reviewing"}).json()) == [api["key"]]
    # The overdue check runs first, so the late card is already in Risk.
    assert keys(client.get("/api/cards", params={"overdue": True}).json()) == [late["key"]]
    assert keys(client.get("/api/cards", params={"lane": "risk"}).json()) == [late["key"]]
    assert keys(client.get("/api/cards", params={"limit": 1}).json()) == [login["key"]]


def test_board_summary(client: TestClient, fake_clock: FakeClock) -> None:
    risky = create(client, "Risky", when_days=10)
    move(client, risky["key"], "working", "risk", reason="Vendor is slow")
    blocked = create(client, "Blocked", blocked=True)
    soon = create(client, "Due soon", when_days=2)
    move(client, soon["key"], "working")
    early = create(client, "Early", when_days=5)
    move(client, early["key"], "working")
    fake_clock.advance(days=1)
    move(client, early["key"], "deployed")

    summary = client.get("/api/board/summary").json()
    assert summary["total"] == 4
    cells = {(c["column"], c["lane"]): c["count"] for c in summary["cells"]}
    assert cells[("working", "risk")] == 1
    assert cells[("working", "on_track")] == 1
    assert cells[("planning", "on_track")] == 1
    assert cells[("deployed", "on_track")] == 1
    assert [(c["key"], c["note"]) for c in summary["at_risk"]] == [(risky["key"], "Vendor is slow")]
    assert keys(summary["blocked"]) == [blocked["key"]]
    assert [(c["key"], c["note"]) for c in summary["due_soon"]] == [
        (soon["key"], "Due in 24 hours")
    ]
    assert [(c["key"], c["note"]) for c in summary["finished_early"]] == [
        (early["key"], "4 days early")
    ]


def test_activity_feed(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, "Watch me", when_days=3)
    fake_clock.advance(hours=1)
    move(client, card["key"], "working", "risk", reason="Unclear scope")
    fake_clock.advance(hours=1)
    client.post(f"/api/cards/{card['key']}/comments", json={"body": "Scoped it"}, headers=WEB)
    fake_clock.advance(hours=1)
    move(client, card["key"], "working", "on_track")

    feed = client.get("/api/activity").json()
    assert [i["type"] for i in feed] == [
        "card_created",
        "card_moved",
        "risk_marked",
        "comment_added",
        "card_moved",
        "risk_ended",
    ]
    assert feed[1]["detail"] == "planning/on_track -> working/risk"
    assert feed[1]["source"] == "web" and feed[1]["actor"] == "Enoch"
    assert feed[2]["detail"] == "manual: Unclear scope"
    assert feed[5]["detail"] == "Risk lasted 2 hours"

    since = (START + timedelta(minutes=90)).isoformat()
    later = client.get("/api/activity", params={"since": since}).json()
    assert [i["type"] for i in later] == ["comment_added", "card_moved", "risk_ended"]
    assert [i["type"] for i in client.get("/api/activity", params={"limit": 2}).json()] == [
        "card_moved",
        "risk_ended",
    ]
