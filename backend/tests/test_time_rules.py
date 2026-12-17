"""Phase 3 gate: every time and risk rule, run against a fake clock that jumps days ahead."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import main, rules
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


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def parse(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value.replace("Z", "+00:00"))


def create(client: TestClient, title: str = "Card", **fields) -> dict:
    response = client.post("/api/cards", json={"title": title, **fields}, headers=WEB)
    assert response.status_code == 201, response.text
    return response.json()


def try_move(client: TestClient, card: dict, column: str, lane: str = "on_track", **extra):
    return client.post(
        f"/api/cards/{card['id']}/move",
        json={"column": column, "lane": lane, **extra},
        headers=WEB,
    )


def move(client: TestClient, card: dict, column: str, lane: str = "on_track", **extra) -> dict:
    response = try_move(client, card, column, lane, **extra)
    assert response.status_code == 200, response.text
    return response.json()


def detail(client: TestClient, card: dict) -> dict:
    return client.get(f"/api/cards/{card['id']}").json()


def board_card(client: TestClient, card: dict) -> dict:
    board = client.get("/api/board").json()
    for column in board["columns"]:
        for lane_cards in column["lanes"].values():
            for c in lane_cards:
                if c["id"] == card["id"]:
                    return c
    raise AssertionError("card not on the board")


# ---------- countdown ----------


def test_countdown_starts_on_first_entry_to_working(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=3)
    assert card["due_at"] is None
    fake_clock.advance(hours=5)
    moved = move(client, card, "working")
    started = START + timedelta(hours=5)
    assert parse(moved["working_started_at"]) == started
    assert parse(moved["due_at"]) == started + timedelta(days=3)
    assert parse(moved["left_planning_at"]) == started


def test_countdown_continues_after_going_back_to_working(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=4)
    first = move(client, card, "working")
    fake_clock.advance(days=1)
    move(client, card, "reviewing")
    fake_clock.advance(days=1)
    again = move(client, card, "working")
    assert again["working_started_at"] == first["working_started_at"]
    assert again["due_at"] == first["due_at"]
    assert parse(again["left_reviewing_at"]) == START + timedelta(days=2)


def test_moving_back_to_planning_keeps_the_countdown(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=2)
    first = move(client, card, "working")
    fake_clock.advance(hours=1)
    back = move(client, card, "planning")
    assert back["due_at"] == first["due_at"]
    assert parse(back["left_working_at"]) == START + timedelta(hours=1)


def test_column_exits_record_the_latest_exit_and_history_keeps_all(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=10)
    move(client, card, "working")
    fake_clock.advance(days=1)
    move(client, card, "reviewing")
    fake_clock.advance(days=1)
    move(client, card, "working")
    fake_clock.advance(days=1)
    final = move(client, card, "reviewing")
    assert parse(final["left_working_at"]) == START + timedelta(days=3)
    moves = detail(client, card)["moves"]
    assert [parse(m["moved_at"]) for m in moves] == [
        START,
        START + timedelta(days=1),
        START + timedelta(days=2),
        START + timedelta(days=3),
    ]


def test_deploying_stamps_deployed_at_and_leaving_stamps_left_deployed(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=5)
    move(client, card, "working")
    fake_clock.advance(days=1)
    deployed = move(client, card, "deployed")
    assert parse(deployed["deployed_at"]) == START + timedelta(days=1)
    assert parse(deployed["left_working_at"]) == START + timedelta(days=1)
    fake_clock.advance(hours=2)
    back = move(client, card, "reviewing")
    assert parse(back["left_deployed_at"]) == START + timedelta(days=1, hours=2)
    assert back["deployed_at"] == deployed["deployed_at"]
    assert back["finish"] is None


def test_timestamps_cannot_be_written_by_clients(client: TestClient) -> None:
    card = create(client)
    for field in ("due_at", "working_started_at", "deployed_at", "risk_marked_at"):
        response = client.patch(f"/api/cards/{card['id']}", json={field: iso(START)})
        assert response.status_code == 422
        assert response.json()["code"] == "field_not_editable"
    response = client.post(
        f"/api/cards/{card['id']}/move",
        json={"column": "working", "lane": "on_track", "due_at": iso(START)},
    )
    assert response.status_code == 422


# ---------- changing the estimate ----------


def test_changing_when_after_the_countdown_moves_the_due_date_and_logs_it(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=2)
    moved = move(client, card, "working")
    fake_clock.advance(days=1)
    response = client.patch(
        f"/api/cards/{card['id']}", json={"when_days": 5, "version": moved["version"]}, headers=WEB
    )
    assert response.status_code == 200
    assert parse(response.json()["due_at"]) == START + timedelta(days=5)
    notes = detail(client, card)["comments"]
    assert len(notes) == 1
    assert notes[0]["author"] == "UltraK"
    assert notes[0]["actor"] == "Enoch"
    assert notes[0]["body"].startswith("When changed from 2 days to 5 days by Enoch.")
    assert "06 Dec 2026 09:00 UTC" in notes[0]["body"]


def test_changing_when_before_the_countdown_sets_no_due_date(client: TestClient) -> None:
    card = create(client, when_days=2)
    response = client.patch(f"/api/cards/{card['id']}", json={"when_days": 4})
    assert response.json()["due_at"] is None
    assert detail(client, card)["comments"] == []


# ---------- manual risk ----------


def test_moving_into_risk_needs_a_reason(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client)
    for reason in (None, "", "   "):
        extra = {} if reason is None else {"reason": reason}
        response = try_move(client, card, "planning", "risk", **extra)
        assert response.status_code == 422
        assert response.json()["code"] == "risk_reason_required"
    assert board_card(client, card)["lane"] == "on_track"


def test_risk_periods_are_stamped_and_kept(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=10)
    move(client, card, "working")
    fake_clock.advance(days=1)
    risky = move(client, card, "working", "risk", reason="  Waiting on the API team ")
    assert parse(risky["risk_marked_at"]) == START + timedelta(days=1)
    assert risky["risk_ended_at"] is None

    fake_clock.advance(hours=6)
    moved_along = move(client, card, "reviewing", "risk")  # stays at risk, no new period
    assert moved_along["risk_marked_at"] == risky["risk_marked_at"]

    fake_clock.advance(hours=6)
    clear = move(client, card, "reviewing", "on_track")
    assert parse(clear["risk_ended_at"]) == START + timedelta(days=1, hours=12)

    fake_clock.advance(days=1)
    again = move(client, card, "reviewing", "risk", reason="QA found a bug")
    assert again["risk_ended_at"] is None

    periods = detail(client, card)["risk_periods"]
    assert [(p["reason"], p["source"], p["actor"]) for p in periods] == [
        ("Waiting on the API team", "manual", "Enoch"),
        ("QA found a bug", "manual", "Enoch"),
    ]
    assert parse(periods[0]["ended_at"]) == START + timedelta(days=1, hours=12)
    assert periods[1]["ended_at"] is None


def test_reaching_deployed_ends_the_risk(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=10)
    move(client, card, "working")
    move(client, card, "working", "risk", reason="Flaky tests")
    fake_clock.advance(days=2)
    deployed = move(client, card, "deployed", "risk")
    assert deployed["column"] == "deployed"
    assert deployed["lane"] == "on_track"
    assert parse(deployed["risk_ended_at"]) == START + timedelta(days=2)
    assert detail(client, card)["risk_periods"][0]["ended_at"] is not None


def test_a_deployed_card_can_still_be_flagged_with_a_reason(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client)
    move(client, card, "deployed")
    flagged = move(client, card, "deployed", "risk", reason="Bug in production")
    assert flagged["lane"] == "risk"


# ---------- overdue check ----------


def test_overdue_card_moves_to_risk_when_the_board_loads(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=2)
    move(client, card, "working")
    fake_clock.advance(days=2)
    assert board_card(client, card)["lane"] == "on_track"  # due now, not past due

    fake_clock.advance(minutes=1)
    on_board = board_card(client, card)
    assert (on_board["column"], on_board["lane"]) == ("working", "risk")

    full = detail(client, card)
    assert parse(full["risk_marked_at"]) == fake_clock.now
    period = full["risk_periods"][0]
    assert (period["reason"], period["source"], period["actor"]) == (
        "Exceeded estimate of 2 days",
        "auto",
        "UltraK",
    )
    last_move = full["moves"][-1]
    assert (last_move["source"], last_move["to_lane"]) == ("system", "risk")
    assert full["version"] == card["version"] + 2


def test_overdue_reason_uses_singular_day(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=1)
    move(client, card, "working")
    fake_clock.advance(days=2)
    client.get("/api/board")
    assert detail(client, card)["risk_periods"][0]["reason"] == "Exceeded estimate of 1 day"


def test_overdue_applies_in_any_column_before_deployed(
    client: TestClient, fake_clock: FakeClock
) -> None:
    planning, reviewing, deployed = (create(client, t, when_days=1) for t in "PRD")
    for c in (planning, reviewing, deployed):
        move(client, c, "working")
    move(client, planning, "planning")
    move(client, reviewing, "reviewing")
    move(client, deployed, "deployed")
    fake_clock.advance(days=3)
    assert board_card(client, planning)["lane"] == "risk"
    assert board_card(client, reviewing)["lane"] == "risk"
    assert board_card(client, deployed)["lane"] == "on_track"


def test_overdue_check_runs_on_its_own(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=1)
    move(client, card, "working")
    fake_clock.advance(days=1, seconds=1)
    assert main.check_overdue_once() == [card["key"]]
    assert main.check_overdue_once() == []  # nothing left to move
    with SessionLocal() as s:
        stored = s.scalar(select(Card).where(Card.key == card["key"]))
        assert stored is not None and stored.lane.value == "risk"


def test_overdue_check_keeps_positions_contiguous(
    client: TestClient, fake_clock: FakeClock
) -> None:
    cards = [create(client, f"C{i}", when_days=1 if i % 2 == 0 else 30) for i in range(5)]
    for c in cards:
        move(client, c, "working")
    existing = create(client, "Already at risk", when_days=30)
    move(client, existing, "working", "risk", reason="Manual")
    fake_clock.advance(days=2)
    board = client.get("/api/board").json()
    working = next(c for c in board["columns"] if c["column"] == "working")["lanes"]
    assert [c["title"] for c in working["on_track"]] == ["C1", "C3"]
    assert [c["title"] for c in working["risk"]] == ["Already at risk", "C0", "C2", "C4"]
    for lane_cards in working.values():
        assert [c["position"] for c in lane_cards] == list(range(len(lane_cards)))


def test_overdue_card_cannot_go_back_on_track(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=1)
    move(client, card, "working")
    fake_clock.advance(days=2)
    client.get("/api/board")
    response = try_move(client, card, "working", "on_track")
    assert response.status_code == 409
    assert response.json()["code"] == "still_overdue"
    assert board_card(client, card)["lane"] == "risk"


def test_extending_the_estimate_lets_an_overdue_card_go_back(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=1)
    move(client, card, "working")
    fake_clock.advance(days=2)
    client.get("/api/board")
    current = detail(client, card)
    client.patch(f"/api/cards/{card['id']}", json={"when_days": 5, "version": current["version"]})
    back = move(client, card, "working", "on_track")
    assert back["lane"] == "on_track"
    assert parse(back["risk_ended_at"]) == fake_clock.now
    assert board_card(client, card)["lane"] == "on_track"  # the check does not move it again


def test_deploying_an_overdue_card_ends_the_risk(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=1)
    move(client, card, "working")
    fake_clock.advance(days=3)
    client.get("/api/board")
    deployed = move(client, card, "deployed", "risk")
    assert (deployed["lane"], deployed["finish"], deployed["early_finish"]) == (
        "on_track",
        "late",
        False,
    )


def test_shortening_the_estimate_can_make_a_card_overdue(
    client: TestClient, fake_clock: FakeClock
) -> None:
    card = create(client, when_days=10)
    moved = move(client, card, "working")
    fake_clock.advance(days=3)
    client.patch(f"/api/cards/{card['id']}", json={"when_days": 2, "version": moved["version"]})
    assert board_card(client, card)["lane"] == "risk"


def test_overdue_check_is_safe_to_run_with_no_cards(fake_clock: FakeClock) -> None:
    with SessionLocal() as s:
        assert rules.run_overdue_check(s) == []


# ---------- finishing ----------


def test_deploying_early_is_flagged(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=5)
    move(client, card, "working")
    fake_clock.advance(days=2, hours=12)
    deployed = move(client, card, "deployed")
    assert deployed["early_finish"] is True
    assert deployed["finish"] == "early"
    assert deployed["days_early"] == 2
    on_board = board_card(client, card)
    assert (on_board["finish"], on_board["days_early"]) == ("early", 2)


def test_deploying_on_the_last_day_is_on_time(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=3)
    move(client, card, "working")
    fake_clock.advance(days=2, hours=20)
    deployed = move(client, card, "deployed")
    assert (deployed["early_finish"], deployed["finish"], deployed["days_early"]) == (
        False,
        "on_time",
        0,
    )


def test_deploying_late_is_late(client: TestClient, fake_clock: FakeClock) -> None:
    card = create(client, when_days=1)
    move(client, card, "working")
    move(client, card, "reviewing")
    fake_clock.advance(days=1, hours=1)
    deployed = move(client, card, "deployed")
    assert (deployed["finish"], deployed["days_early"]) == ("late", None)


def test_card_without_a_countdown_has_no_finish(client: TestClient) -> None:
    card = create(client)
    deployed = move(client, card, "deployed")
    assert (deployed["finish"], deployed["early_finish"]) == (None, False)


def test_reordering_in_deployed_does_not_celebrate_again(
    client: TestClient, fake_clock: FakeClock
) -> None:
    first, second = create(client, "A", when_days=5), create(client, "B", when_days=5)
    for c in (first, second):
        move(client, c, "working")
    fake_clock.advance(days=1)
    assert move(client, first, "deployed")["early_finish"] is True
    move(client, second, "deployed")
    reordered = move(client, first, "deployed", position=1)
    assert reordered["early_finish"] is False
    assert reordered["finish"] == "early"
