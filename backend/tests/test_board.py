from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import DEFAULT_BOARD_ID, BoardColumn, Card, Lane


def test_seeded_board_has_four_columns_and_two_lanes(client: TestClient) -> None:
    response = client.get("/api/board")
    assert response.status_code == 200
    board = response.json()
    assert board["id"] == str(DEFAULT_BOARD_ID)
    assert board["name"] == "UltraK"
    assert [c["column"] for c in board["columns"]] == [
        "planning",
        "working",
        "reviewing",
        "deployed",
    ]
    for column in board["columns"]:
        assert column["lanes"] == {"on_track": [], "risk": []}


def test_board_groups_cards_by_column_and_lane(client: TestClient, session: Session) -> None:
    session.add_all(
        [
            Card(board_id=DEFAULT_BOARD_ID, title="Second", position=1),
            Card(board_id=DEFAULT_BOARD_ID, title="First", position=0),
            Card(
                board_id=DEFAULT_BOARD_ID,
                title="Late one",
                column=BoardColumn.working,
                lane=Lane.risk,
            ),
        ]
    )
    session.commit()

    columns = {c["column"]: c["lanes"] for c in client.get("/api/board").json()["columns"]}
    assert [c["title"] for c in columns["planning"]["on_track"]] == ["First", "Second"]
    assert [c["title"] for c in columns["working"]["risk"]] == ["Late one"]
    assert columns["reviewing"] == {"on_track": [], "risk": []}
