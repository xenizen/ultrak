"""Card endpoints: create, read, edit, delete, move and comment.

Writes that touch positions lock the board row first, so two moves at the same moment
are applied one after the other and positions in each cell stay 0, 1, 2, ... without gaps.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.actor import ActorDep
from app.db import get_session
from app.errors import ApiError, card_not_found
from app.models import DEFAULT_BOARD_ID, Board, BoardColumn, Card, CardMove, Comment, Lane
from app.schemas import (
    CardCreate,
    CardDetail,
    CardOut,
    CardUpdate,
    CommentCreate,
    CommentOut,
    ErrorOut,
    MoveRequest,
)

SessionDep = Annotated[Session, Depends(get_session)]

router = APIRouter(
    prefix="/api/cards",
    tags=["cards"],
    responses={
        404: {"model": ErrorOut, "description": "card_not_found"},
        422: {"model": ErrorOut, "description": "validation_error or field_not_editable"},
    },
)

CONFLICT = {409: {"model": ErrorOut, "description": "version_conflict"}}


# ---------- helpers ----------


def lock_board(session: Session, board_id: uuid.UUID = DEFAULT_BOARD_ID) -> Board:
    board = session.scalar(select(Board).where(Board.id == board_id).with_for_update())
    if board is None:
        raise ApiError(404, "board_not_found", "The board does not exist. Run the migrations.")
    return board


def get_card_for_update(session: Session, card_id: uuid.UUID) -> Card:
    card = session.scalar(select(Card).where(Card.id == card_id).with_for_update())
    if card is None:
        raise card_not_found(card_id)
    return card


def check_version(card: Card, version: int | None) -> None:
    if version is not None and version != card.version:
        raise ApiError(
            409,
            "version_conflict",
            f"{card.key} changed since you loaded it (you have version {version}, the "
            f"board has version {card.version}). Reload the card and try again.",
            current_version=card.version,
        )


def comment_count(session: Session, card_id: uuid.UUID) -> int:
    return session.scalar(select(func.count()).where(Comment.card_id == card_id)) or 0


def card_out(session: Session, card: Card) -> CardOut:
    out = CardOut.model_validate(card)
    out.comment_count = comment_count(session, card.id)
    return out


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


# ---------- endpoints ----------


@router.post("", status_code=status.HTTP_201_CREATED)
def create_card(payload: CardCreate, session: SessionDep, actor: ActorDep) -> CardOut:
    """Create a card in Planning, On Track, at the bottom of that cell."""
    board = lock_board(session)
    card = Card(
        board_id=board.id,
        column=BoardColumn.planning,
        lane=Lane.on_track,
        position=cell_size(session, board.id, BoardColumn.planning, Lane.on_track),
        source=actor.source,
        **payload.model_dump(),
    )
    session.add(card)
    session.commit()
    session.refresh(card)
    return card_out(session, card)


@router.get("/{card_id}")
def get_card(card_id: uuid.UUID, session: SessionDep) -> CardDetail:
    """One card with its notes, move history and risk history."""
    card = session.scalar(
        select(Card)
        .where(Card.id == card_id)
        .options(
            selectinload(Card.comments),
            selectinload(Card.moves),
            selectinload(Card.risk_periods),
        )
    )
    if card is None:
        raise card_not_found(card_id)
    detail = CardDetail.model_validate(card)
    detail.comment_count = len(card.comments)
    return detail


@router.patch("/{card_id}", responses=CONFLICT)
def update_card(
    card_id: uuid.UUID, payload: CardUpdate, session: SessionDep, _actor: ActorDep
) -> CardOut:
    """Edit title, hero, why, what, how, when_days, however or blocked.

    Send the card's version to make sure you are not overwriting a newer change.
    """
    card = get_card_for_update(session, card_id)
    check_version(card, payload.version)
    changes = payload.model_dump(exclude_unset=True, exclude={"version"})
    changes = {k: v for k, v in changes.items() if v is not None and getattr(card, k) != v}
    if changes:
        for field, value in changes.items():
            setattr(card, field, value)
        card.version += 1
        session.commit()
        session.refresh(card)
    else:
        session.rollback()
    return card_out(session, card)


@router.delete("/{card_id}", status_code=status.HTTP_204_NO_CONTENT, responses=CONFLICT)
def delete_card(
    card_id: uuid.UUID,
    session: SessionDep,
    _actor: ActorDep,
    version: Annotated[int | None, Query(ge=1, description="Refuse if the card changed")] = None,
) -> Response:
    """Delete a card with its notes and history."""
    lock_board(session)
    card = get_card_for_update(session, card_id)
    check_version(card, version)
    board_id, column, lane, position = card.board_id, card.column, card.lane, card.position
    session.delete(card)
    session.flush()
    shift_positions(session, board_id, column, lane, from_position=position + 1, by=-1)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{card_id}/move", responses=CONFLICT)
def move_card(
    card_id: uuid.UUID, payload: MoveRequest, session: SessionDep, actor: ActorDep
) -> CardOut:
    """Move a card to any column and lane, and a place within that cell.

    A change of column or lane is recorded in the card's move history. Reordering
    inside the same cell only changes positions.
    """
    board = lock_board(session)
    card = get_card_for_update(session, card_id)
    check_version(card, payload.version)

    from_column, from_lane, from_position = card.column, card.lane, card.position
    same_cell = (payload.column, payload.lane) == (from_column, from_lane)

    # Close the gap the card leaves behind, then open one where it lands.
    shift_positions(
        session, board.id, from_column, from_lane, from_position=from_position + 1, by=-1
    )
    others = cell_size(session, board.id, payload.column, payload.lane) - (1 if same_cell else 0)
    position = others if payload.position is None else min(payload.position, others)

    if same_cell and position == from_position:
        session.rollback()
        return card_out(session, card)

    shift_positions(
        session,
        board.id,
        payload.column,
        payload.lane,
        from_position=position,
        by=1,
        exclude=card.id,
    )
    card.column, card.lane, card.position = payload.column, payload.lane, position
    card.version += 1
    if not same_cell:
        session.add(
            CardMove(
                card_id=card.id,
                from_column=from_column,
                to_column=payload.column,
                from_lane=from_lane,
                to_lane=payload.lane,
                source=actor.source,
                actor=actor.name,
            )
        )
    session.commit()
    session.refresh(card)
    return card_out(session, card)


@router.post("/{card_id}/comments", status_code=status.HTTP_201_CREATED)
def add_comment(
    card_id: uuid.UUID, payload: CommentCreate, session: SessionDep, actor: ActorDep
) -> CommentOut:
    """Add a note to the card's running comments (append only)."""
    if session.get(Card, card_id) is None:
        raise card_not_found(card_id)
    comment = Comment(
        card_id=card_id,
        body=payload.body,
        author=payload.author or actor.name,
        source=actor.source,
        actor=actor.name,
    )
    session.add(comment)
    session.commit()
    session.refresh(comment)
    return CommentOut.model_validate(comment)
