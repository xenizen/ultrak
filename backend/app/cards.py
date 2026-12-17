"""Card endpoints: create, read, edit, delete, move and comment.

Writes that touch positions lock the board row first (see app.positions). Moves and
estimate changes go through the time and risk rules in app.rules.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import clock, rules
from app.actor import ActorDep
from app.auth import require_access
from app.db import get_session
from app.errors import ApiError, card_not_found
from app.models import CARD_KEY_PREFIX, BoardColumn, Card, Comment, Lane
from app.positions import cell_size, lock_board, shift_positions
from app.schemas import (
    CardCreate,
    CardDetail,
    CardOut,
    CardUpdate,
    CommentCreate,
    CommentOut,
    ErrorOut,
    MoveRequest,
    MoveResult,
)

SessionDep = Annotated[Session, Depends(get_session)]

router = APIRouter(
    prefix="/api/cards",
    tags=["cards"],
    dependencies=[Depends(require_access)],
    responses={
        404: {"model": ErrorOut, "description": "card_not_found"},
        422: {
            "model": ErrorOut,
            "description": "validation_error, field_not_editable or risk_reason_required",
        },
    },
)

CONFLICT = {409: {"model": ErrorOut, "description": "version_conflict"}}
MOVE_CONFLICT = {409: {"model": ErrorOut, "description": "version_conflict or still_overdue"}}


CardRef = Annotated[
    str, Path(description="The card's id (a UUID) or its key, such as UK-42", max_length=64)
]


# ---------- helpers ----------


def card_condition(ref: str):
    """A WHERE clause for a card named by id or by key (UK-42, uk-42 or just 42)."""
    text = ref.strip()
    upper = text.upper()
    if upper.startswith(CARD_KEY_PREFIX):
        upper = upper[len(CARD_KEY_PREFIX) :]
    if upper.isdigit():
        return Card.number == int(upper)
    try:
        return Card.id == uuid.UUID(text)
    except ValueError:
        raise card_not_found(ref) from None


def get_card_for_update(session: Session, ref: str | uuid.UUID) -> Card:
    card = session.scalar(select(Card).where(card_condition(str(ref))).with_for_update())
    if card is None:
        raise card_not_found(ref)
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
        created_at=clock.now(),
        **payload.model_dump(),
    )
    session.add(card)
    session.commit()
    session.refresh(card)
    return card_out(session, card)


@router.get("/{card_id}")
def get_card(card_id: CardRef, session: SessionDep) -> CardDetail:
    """One card with its notes, move history and risk history."""
    card = session.scalar(
        select(Card)
        .where(card_condition(card_id))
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
    card_id: CardRef, payload: CardUpdate, session: SessionDep, actor: ActorDep
) -> CardOut:
    """Edit title, hero, why, what, how, when_days, however or blocked.

    Send the card's version to make sure you are not overwriting a newer change.
    Changing when_days after the countdown started moves the due date and adds a note.
    """
    card = get_card_for_update(session, card_id)
    check_version(card, payload.version)
    changes = payload.model_dump(exclude_unset=True, exclude={"version"})
    changes = {k: v for k, v in changes.items() if v is not None and getattr(card, k) != v}
    if changes:
        old_days = card.when_days
        for field, value in changes.items():
            setattr(card, field, value)
        if "when_days" in changes:
            rules.change_estimate(session, card, old_days, source=actor.source, actor=actor.name)
        card.version += 1
        session.commit()
        session.refresh(card)
    else:
        session.rollback()
    return card_out(session, card)


@router.delete("/{card_id}", status_code=status.HTTP_204_NO_CONTENT, responses=CONFLICT)
def delete_card(
    card_id: CardRef,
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


@router.post("/{card_id}/move", responses=MOVE_CONFLICT)
def move_card(
    card_id: CardRef, payload: MoveRequest, session: SessionDep, actor: ActorDep
) -> MoveResult:
    """Move a card to any column and lane, and a place within that cell.

    The server stamps every time the move affects: column exits, the start of the
    countdown, deployed_at, and the start or end of a risk period.

    - A move from On Track into Risk needs a `reason` (422 risk_reason_required).
    - A card past its due date cannot leave Risk for On Track until its estimate is
      extended or it reaches Deployed (409 still_overdue).
    - Reaching Deployed ends a risk, so a card moved from Risk into Deployed lands On Track.
    - `early_finish` is true when this move deployed the card a day or more early.

    Reordering inside the same cell only changes positions.
    """
    board = lock_board(session)
    card = get_card_for_update(session, card_id)
    check_version(card, payload.version)
    now = clock.now()

    column = payload.column
    lane = rules.landing_lane(card, column, payload.lane)
    reason = rules.check_move_allowed(card, column, lane, payload.reason, now)

    from_column, from_lane, from_position = card.column, card.lane, card.position
    same_cell = (column, lane) == (from_column, from_lane)

    # Close the gap the card leaves behind, then open one where it lands.
    shift_positions(
        session, board.id, from_column, from_lane, from_position=from_position + 1, by=-1
    )
    others = cell_size(session, board.id, column, lane) - (1 if same_cell else 0)
    # A redirected move (Risk into Deployed lands On Track) goes to the bottom of that cell.
    wanted = payload.position if lane == payload.lane else None
    position = others if wanted is None else min(wanted, others)

    if same_cell and position == from_position:
        session.rollback()
        return move_result(session, card, early_finish=False)

    shift_positions(session, board.id, column, lane, from_position=position, by=1, exclude=card.id)
    card.position = position
    early = rules.apply_transition(
        session,
        card,
        column,
        lane,
        now=now,
        source=actor.source,
        actor=actor.name,
        reason=reason,
    )
    card.version += 1
    session.commit()
    session.refresh(card)
    return move_result(session, card, early_finish=early)


def move_result(session: Session, card: Card, *, early_finish: bool) -> MoveResult:
    out = MoveResult.model_validate(card)
    out.comment_count = comment_count(session, card.id)
    out.early_finish = early_finish
    return out


@router.post("/{card_id}/comments", status_code=status.HTTP_201_CREATED)
def add_comment(
    card_id: CardRef, payload: CommentCreate, session: SessionDep, actor: ActorDep
) -> CommentOut:
    """Add a note to the card's running comments (append only)."""
    card = session.scalar(select(Card).where(card_condition(card_id)))
    if card is None:
        raise card_not_found(card_id)
    comment = Comment(
        card_id=card.id,
        body=payload.body,
        author=payload.author or actor.name,
        source=actor.source,
        actor=actor.name,
        created_at=clock.now(),
    )
    session.add(comment)
    session.commit()
    session.refresh(comment)
    return CommentOut.model_validate(comment)
