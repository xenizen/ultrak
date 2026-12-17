from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db import SessionLocal
from app.models import Card

WEB = {"X-UltraK-Source": "web", "X-UltraK-Actor": "Enoch"}
CLAUDE = {"X-UltraK-Source": "claude", "X-UltraK-Actor": "Claude"}


@pytest.fixture(autouse=True)
def clean_cards() -> Iterator[None]:
    yield
    with SessionLocal() as s:
        s.execute(delete(Card))
        s.commit()


def create(client: TestClient, title: str, headers: dict | None = None, **fields) -> dict:
    response = client.post("/api/cards", json={"title": title, **fields}, headers=headers or WEB)
    assert response.status_code == 201, response.text
    return response.json()


def move(client: TestClient, card: dict, column: str, lane: str = "on_track", **extra) -> dict:
    response = client.post(
        f"/api/cards/{card['id']}/move",
        json={"column": column, "lane": lane, **extra},
        headers=WEB,
    )
    assert response.status_code == 200, response.text
    return response.json()


def cell(client: TestClient, column: str, lane: str = "on_track") -> list[str]:
    board = client.get("/api/board").json()
    lanes = next(c["lanes"] for c in board["columns"] if c["column"] == column)
    return [c["title"] for c in lanes[lane]]


# ---------- create ----------


def test_create_card_with_every_field(client: TestClient) -> None:
    card = create(
        client,
        "  Add login page  ",
        hero="Enoch",
        why="People need to sign in",
        what="A form with email and password",
        how="FastAPI route plus a React form",
        when_days=3,
        however="Check password reset too",
        blocked=True,
    )
    assert card["title"] == "Add login page"
    assert card["hero"] == "Enoch"
    assert card["when_days"] == 3
    assert card["blocked"] is True
    assert card["column"] == "planning"
    assert card["lane"] == "on_track"
    assert card["position"] == 0
    assert card["version"] == 1
    assert card["source"] == "web"
    assert card["key"].startswith("UK-")
    assert card["comment_count"] == 0


def test_new_cards_go_to_the_bottom_of_planning(client: TestClient) -> None:
    create(client, "First")
    second = create(client, "Second")
    assert second["position"] == 1
    assert cell(client, "planning") == ["First", "Second"]


def test_create_records_source_and_defaults_to_api(client: TestClient) -> None:
    assert create(client, "By Claude", headers=CLAUDE)["source"] == "claude"
    assert client.post("/api/cards", json={"title": "Plain"}).json()["source"] == "api"


def test_create_cannot_choose_column_or_timestamps(client: TestClient) -> None:
    response = client.post(
        "/api/cards", json={"title": "Sneaky", "column": "deployed", "deployed_at": "2026-01-01"}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "field_not_editable"
    assert body["fields"] == ["column", "deployed_at"]
    assert "/move" in body["message"]
    assert "set by the server" in body["message"]


@pytest.mark.parametrize(
    "payload",
    [{"title": ""}, {"title": "   "}, {"title": "x", "when_days": 0}, {}],
)
def test_create_validation_errors_are_clear(client: TestClient, payload: dict) -> None:
    response = client.post("/api/cards", json=payload)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["message"]
    assert body["details"][0]["field"] in {"title", "when_days"}


def test_unknown_source_header_is_refused(client: TestClient) -> None:
    response = client.post("/api/cards", json={"title": "x"}, headers={"X-UltraK-Source": "system"})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_source"


# ---------- read ----------


def test_get_card_includes_comments_and_history(client: TestClient) -> None:
    card = create(client, "Detail")
    client.post(f"/api/cards/{card['id']}/comments", json={"body": "Started"}, headers=WEB)
    move(client, card, "working")

    detail = client.get(f"/api/cards/{card['id']}").json()
    assert detail["comment_count"] == 1
    assert [c["body"] for c in detail["comments"]] == ["Started"]
    assert detail["moves"][0]["from_column"] == "planning"
    assert detail["moves"][0]["to_column"] == "working"
    assert detail["risk_periods"] == []


def test_missing_card_returns_card_not_found(client: TestClient) -> None:
    response = client.get("/api/cards/00000000-0000-4000-8000-00000000ffff")
    assert response.status_code == 404
    assert response.json()["code"] == "card_not_found"


def test_board_shows_keys_versions_and_comment_counts(client: TestClient) -> None:
    card = create(client, "Counted")
    for body in ("one", "two"):
        client.post(f"/api/cards/{card['id']}/comments", json={"body": body})
    board = client.get("/api/board").json()
    summary = board["columns"][0]["lanes"]["on_track"][0]
    assert summary["key"] == card["key"]
    assert summary["version"] == 1
    assert summary["comment_count"] == 2


# ---------- edit ----------


def test_edit_fields_bumps_version(client: TestClient) -> None:
    card = create(client, "Edit me")
    response = client.patch(
        f"/api/cards/{card['id']}",
        json={"title": "Edited", "hero": "Dana", "when_days": 5, "blocked": True, "version": 1},
        headers=WEB,
    )
    assert response.status_code == 200
    edited = response.json()
    assert (edited["title"], edited["hero"], edited["when_days"], edited["blocked"]) == (
        "Edited",
        "Dana",
        5,
        True,
    )
    assert edited["version"] == 2


def test_edit_with_no_real_change_keeps_version(client: TestClient) -> None:
    card = create(client, "Same", hero="Enoch")
    edited = client.patch(f"/api/cards/{card['id']}", json={"hero": "Enoch"}).json()
    assert edited["version"] == 1


def test_stale_edit_is_refused(client: TestClient) -> None:
    card = create(client, "Shared")
    client.patch(f"/api/cards/{card['id']}", json={"why": "browser edit", "version": 1})
    response = client.patch(
        f"/api/cards/{card['id']}", json={"why": "claude edit", "version": 1}, headers=CLAUDE
    )
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "version_conflict"
    assert body["current_version"] == 2
    assert card["key"] in body["message"]
    assert client.get(f"/api/cards/{card['id']}").json()["why"] == "browser edit"


@pytest.mark.parametrize(
    "field,value", [("column", "working"), ("lane", "risk"), ("due_at", "2026-01-01T00:00:00Z")]
)
def test_edit_refuses_move_and_server_fields(client: TestClient, field: str, value: str) -> None:
    card = create(client, "Locked fields")
    response = client.patch(f"/api/cards/{card['id']}", json={field: value})
    assert response.status_code == 422
    assert response.json()["code"] == "field_not_editable"


# ---------- delete ----------


def test_delete_card_closes_the_gap(client: TestClient) -> None:
    first = create(client, "A")
    create(client, "B")
    create(client, "C")
    assert client.delete(f"/api/cards/{first['id']}").status_code == 204
    board = client.get("/api/board").json()
    cards = board["columns"][0]["lanes"]["on_track"]
    assert [(c["title"], c["position"]) for c in cards] == [("B", 0), ("C", 1)]
    assert client.get(f"/api/cards/{first['id']}").status_code == 404


def test_stale_delete_is_refused(client: TestClient) -> None:
    card = create(client, "Keep")
    client.patch(f"/api/cards/{card['id']}", json={"hero": "Dana"})
    response = client.delete(f"/api/cards/{card['id']}?version=1")
    assert response.status_code == 409
    assert client.get(f"/api/cards/{card['id']}").status_code == 200


# ---------- move ----------


def test_move_to_another_column_records_history(client: TestClient) -> None:
    card = create(client, "Mover")
    moved = move(client, card, "working")
    assert (moved["column"], moved["lane"], moved["position"]) == ("working", "on_track", 0)
    assert moved["version"] == 2

    history = client.get(f"/api/cards/{card['id']}").json()["moves"]
    assert len(history) == 1
    assert history[0]["source"] == "web"
    assert history[0]["actor"] == "Enoch"


def test_move_between_lanes_and_backwards(client: TestClient) -> None:
    card = create(client, "Wanderer")
    move(client, card, "reviewing")
    move(client, card, "reviewing", "risk", reason="Waiting on a review")
    move(client, card, "working", "on_track")
    history = client.get(f"/api/cards/{card['id']}").json()["moves"]
    assert [(m["to_column"], m["to_lane"]) for m in history] == [
        ("reviewing", "on_track"),
        ("reviewing", "risk"),
        ("working", "on_track"),
    ]


def test_move_into_a_position_shifts_others_down(client: TestClient) -> None:
    a, b = create(client, "A"), create(client, "B")
    move(client, a, "working")
    move(client, b, "working")
    c = create(client, "C")
    move(client, c, "working", position=1)
    assert cell(client, "working") == ["A", "C", "B"]
    assert cell(client, "planning") == []


def test_reorder_within_a_cell(client: TestClient) -> None:
    a = create(client, "A")
    create(client, "B")
    create(client, "C")
    moved = move(client, a, "planning", position=2)
    assert moved["position"] == 2
    assert cell(client, "planning") == ["B", "C", "A"]
    # Reordering is not a move between cells, so it is not in the history.
    assert client.get(f"/api/cards/{a['id']}").json()["moves"] == []


def test_position_past_the_end_goes_to_the_bottom(client: TestClient) -> None:
    a, b = create(client, "A"), create(client, "B")
    move(client, a, "deployed")
    moved = move(client, b, "deployed", position=99)
    assert moved["position"] == 1


def test_move_to_same_place_changes_nothing(client: TestClient) -> None:
    card = create(client, "Still")
    moved = move(client, card, "planning", position=0)
    assert moved["version"] == 1


def test_positions_stay_contiguous_after_many_moves(client: TestClient) -> None:
    cards = [create(client, f"Card {i}") for i in range(6)]
    plan = [
        (0, "working", "on_track", 0),
        (3, "working", "on_track", 0),
        (5, "working", "risk", None),
        (1, "planning", "on_track", 0),
        (3, "planning", "risk", 0),
        (2, "working", "on_track", 1),
    ]
    for index, column, lane, position in plan:
        extra = {} if position is None else {"position": position}
        if lane == "risk":
            extra["reason"] = "Testing"
        move(client, cards[index], column, lane, **extra)

    board = client.get("/api/board").json()
    for column in board["columns"]:
        for lane_cards in column["lanes"].values():
            assert [c["position"] for c in lane_cards] == list(range(len(lane_cards)))


def test_stale_move_is_refused(client: TestClient) -> None:
    card = create(client, "Raced")
    move(client, card, "working", version=1)
    response = client.post(
        f"/api/cards/{card['id']}/move",
        json={"column": "reviewing", "lane": "on_track", "version": 1},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "version_conflict"


def test_move_rejects_unknown_column(client: TestClient) -> None:
    card = create(client, "Lost")
    response = client.post(
        f"/api/cards/{card['id']}/move", json={"column": "done", "lane": "on_track"}
    )
    assert response.status_code == 422
    assert response.json()["details"][0]["field"] == "column"


# ---------- comments ----------


def test_add_comment_records_author_source_and_actor(client: TestClient) -> None:
    card = create(client, "Noted")
    response = client.post(
        f"/api/cards/{card['id']}/comments", json={"body": "  Looks good  "}, headers=CLAUDE
    )
    assert response.status_code == 201
    comment = response.json()
    assert comment["body"] == "Looks good"
    assert comment["author"] == "Claude"
    assert comment["source"] == "claude"
    assert comment["actor"] == "Claude"


def test_comments_are_listed_oldest_first(client: TestClient) -> None:
    card = create(client, "Thread")
    for body in ("first", "second", "third"):
        client.post(f"/api/cards/{card['id']}/comments", json={"body": body})
    comments = client.get(f"/api/cards/{card['id']}").json()["comments"]
    assert [c["body"] for c in comments] == ["first", "second", "third"]


def test_empty_comment_is_refused(client: TestClient) -> None:
    card = create(client, "Quiet")
    response = client.post(f"/api/cards/{card['id']}/comments", json={"body": "  "})
    assert response.status_code == 422


def test_comment_on_missing_card(client: TestClient) -> None:
    response = client.post(
        "/api/cards/00000000-0000-4000-8000-00000000ffff/comments", json={"body": "hi"}
    )
    assert response.status_code == 404
    assert response.json()["code"] == "card_not_found"
