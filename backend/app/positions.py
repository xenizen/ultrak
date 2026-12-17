"""Board locking and card positions within a cell.

Writes that touch positions lock the board row first, so two moves at the same moment
(or a move and the overdue check) are applied one after the other and positions in each
cell stay 0, 1, 2, ... without gaps.
"""

import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import DEFAULT_BOARD_ID, Board, BoardColumn, Card, Lane


def lock_board(session: Session, board_id: uuid.UUID = DEFAULT_BOARD_ID) -> Board:
    board = session.scalar(select(Board).where(Board.id == board_id).with_for_update())
    if board is None:
        raise ApiError(404, "board_not_found", "The board does not exist. Run the migrations.")
    return board


def cell_size(session: Session, board_id: uuid.UUID, column: BoardColumn, lane: Lane) -> int:
    return (
        session.scalar(
            select(func.count()).where(
                Card.board_id == board_id, Card.column == column, Card.lane == lane
            )
        )
        or 0
    )


def shift_positions(
    session: Session,
    board_id: uuid.UUID,
    column: BoardColumn,
    lane: Lane,
    *,
    from_position: int,
    by: int,
    exclude: uuid.UUID | None = None,
) -> None:
    """Add `by` to the position of every card in a cell at or below `from_position`."""
    stmt = (
        update(Card)
        .where(
            Card.board_id == board_id,
            Card.column == column,
            Card.lane == lane,
            Card.position >= from_position,
        )
        .values(position=Card.position + by)
        .execution_options(synchronize_session=False)
    )
    if exclude is not None:
        stmt = stmt.where(Card.id != exclude)
    session.execute(stmt)
