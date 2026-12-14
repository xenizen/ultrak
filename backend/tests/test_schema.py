import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    DEFAULT_BOARD_ID,
    BoardColumn,
    Card,
    CardMove,
    ChangeSource,
    Comment,
    Lane,
    RiskPeriod,
    RiskSource,
)


def test_new_card_starts_in_planning_on_track(session: Session) -> None:
    card = Card(board_id=DEFAULT_BOARD_ID, title="Set up CI")
    session.add(card)
    session.commit()
    session.refresh(card)

    assert card.column == BoardColumn.planning
    assert card.lane == Lane.on_track
    assert card.when_days == 1
    assert card.blocked is False
    assert card.created_at.tzinfo is not None
    assert card.key == f"UK-{card.number}"
    assert card.version == 1
    # Server-stamped times stay empty until the card moves.
    assert card.working_started_at is None
    assert card.due_at is None
    assert card.risk_marked_at is None


@pytest.mark.parametrize("when_days", [0, -3])
def test_when_days_must_be_at_least_one(session: Session, when_days: int) -> None:
    session.add(Card(board_id=DEFAULT_BOARD_ID, title="Bad estimate", when_days=when_days))
    with pytest.raises(IntegrityError):
        session.commit()


def test_deleting_a_card_removes_its_history(session: Session) -> None:
    card = Card(board_id=DEFAULT_BOARD_ID, title="Short lived")
    card.moves.append(
        CardMove(
            from_column=BoardColumn.planning,
            to_column=BoardColumn.working,
            from_lane=Lane.on_track,
            to_lane=Lane.on_track,
            source=ChangeSource.web,
        )
    )
    card.risk_periods.append(RiskPeriod(reason="Waiting on vendor", source=RiskSource.manual))
    card.comments.append(Comment(author="Enoch", body="Started"))
    session.add(card)
    session.commit()

    session.delete(card)
    session.commit()

    for model in (CardMove, RiskPeriod, Comment):
        assert session.scalar(select(func.count()).select_from(model)) == 0


def test_card_keys_are_unique_and_increase(session: Session) -> None:
    first = Card(board_id=DEFAULT_BOARD_ID, title="One")
    second = Card(board_id=DEFAULT_BOARD_ID, title="Two")
    session.add(first)
    session.flush()
    session.add(second)
    session.commit()
    assert second.number > first.number
    assert second.key == f"UK-{second.number}"
