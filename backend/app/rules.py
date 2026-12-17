"""The time and risk rules: the heart of UltraK.

All of these run on the server, with times from app.clock, so no client can write a
timestamp or skip a rule.

Countdown
    The first time a card enters Working, working_started_at is stamped and
    due_at = working_started_at + when_days calendar days. Moving back to Working later
    does not restart it. Changing when_days afterwards moves due_at and leaves a note.

Column exits
    Leaving a column stamps left_<column>_at (the latest exit; card_moves keeps them all).
    Entering Deployed stamps deployed_at.

Risk
    Moving a card from On Track into Risk needs a reason and opens a risk period
    (risk_marked_at). Leaving Risk closes it (risk_ended_at). Reaching Deployed also ends
    the risk: a card dragged from Risk into Deployed lands in Deployed, On Track.
    The overdue check moves every card past its due date that is not Deployed into Risk,
    with the reason "Exceeded estimate of N days". An overdue card cannot go back to
    On Track until its estimate is extended or it is Deployed, so it never bounces back.

Finish
    A card that reaches Deployed at least a day before its due date finished early, and
    the move response says so; on or before the due date is on time; after it is late.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.errors import ApiError
from app.models import (
    BoardColumn,
    Card,
    CardMove,
    ChangeSource,
    Comment,
    Lane,
    RiskPeriod,
    RiskSource,
)
from app.positions import cell_size, lock_board, shift_positions

logger = logging.getLogger(__name__)

DAY = timedelta(days=1)
# Name shown on changes the server makes by itself, such as the overdue check.
SYSTEM_ACTOR = "UltraK"
MAX_REASON_LENGTH = 500


def plural_days(n: int) -> str:
    return f"{n} day{'' if n == 1 else 's'}"


def overdue_reason(card: Card) -> str:
    return f"Exceeded estimate of {plural_days(card.when_days)}"


def is_overdue(card: Card, now: datetime) -> bool:
    """Past its due date and not yet Deployed."""
    return card.due_at is not None and card.column != BoardColumn.deployed and now > card.due_at


def landing_lane(card: Card, column: BoardColumn, lane: Lane) -> Lane:
    """The lane a move really lands in. Reaching Deployed ends a risk, so a card dragged
    from Risk into Deployed's Risk cell lands On Track instead."""
    if (
        column == BoardColumn.deployed
        and card.column != BoardColumn.deployed
        and card.lane == Lane.risk
        and lane == Lane.risk
    ):
        return Lane.on_track
    return lane


def check_move_allowed(
    card: Card, column: BoardColumn, lane: Lane, reason: str | None, now: datetime
) -> str | None:
    """Refuse a move the risk rules forbid. Returns the cleaned risk reason, if any."""
    if card.lane == Lane.on_track and lane == Lane.risk:
        cleaned = (reason or "").strip()
        if not cleaned:
            raise ApiError(
                422,
                "risk_reason_required",
                f"Say why {card.key} is at risk: send a reason with a move into Risk.",
            )
        if len(cleaned) > MAX_REASON_LENGTH:
            raise ApiError(
                422,
                "validation_error",
                f"reason: must be at most {MAX_REASON_LENGTH} characters.",
            )
        return cleaned
    if (
        card.lane == Lane.risk
        and lane == Lane.on_track
        and column != BoardColumn.deployed
        and card.due_at is not None
        and now > card.due_at
    ):
        raise ApiError(
            409,
            "still_overdue",
            f"{card.key} is past its due date, so it stays in Risk. Extend When (days) "
            "or move it to Deployed first.",
            due_at=card.due_at.isoformat(),
        )
    return None


def _open_risk_period(session: Session, card: Card) -> RiskPeriod | None:
    return session.scalar(
        select(RiskPeriod)
        .where(RiskPeriod.card_id == card.id, RiskPeriod.ended_at.is_(None))
        .order_by(RiskPeriod.marked_at.desc())
        .limit(1)
    )


def apply_transition(
    session: Session,
    card: Card,
    column: BoardColumn,
    lane: Lane,
    *,
    now: datetime,
    source: ChangeSource,
    actor: str,
    reason: str | None = None,
    risk_source: RiskSource = RiskSource.manual,
) -> bool:
    """Move a card to a column and lane, stamping every time the rules call for.

    The caller sets the card's position and version. Returns True when this move made the
    card finish early (it entered Deployed at least a day before its due date).
    """
    from_column, from_lane = card.column, card.lane
    if (column, lane) == (from_column, from_lane):
        return False

    if column != from_column:
        setattr(card, f"left_{from_column.value}_at", now)
        if column == BoardColumn.working and card.working_started_at is None:
            card.working_started_at = now
            card.due_at = now + card.when_days * DAY
        if column == BoardColumn.deployed:
            card.deployed_at = now

    if from_lane == Lane.on_track and lane == Lane.risk:
        session.add(
            RiskPeriod(
                card_id=card.id,
                reason=reason or "",
                source=risk_source,
                actor=actor,
                marked_at=now,
            )
        )
        card.risk_marked_at = now
        card.risk_ended_at = None
    elif from_lane == Lane.risk and lane == Lane.on_track:
        period = _open_risk_period(session, card)
        if period is not None:
            period.ended_at = now
        card.risk_ended_at = now

    card.column, card.lane = column, lane
    session.add(
        CardMove(
            card_id=card.id,
            from_column=from_column,
            to_column=column,
            from_lane=from_lane,
            to_lane=lane,
            moved_at=now,
            source=source,
            actor=actor,
        )
    )
    return (
        column != from_column
        and column == BoardColumn.deployed
        and card.days_early is not None
        and card.days_early >= 1
    )


def change_estimate(
    session: Session, card: Card, old_days: int, *, source: ChangeSource, actor: str
) -> None:
    """After when_days changed: move the due date if the countdown has started, and log it."""
    if card.working_started_at is None:
        return
    old_due = card.due_at
    card.due_at = card.working_started_at + card.when_days * DAY
    by = f" by {actor}" if actor else ""
    old_text = f" from {old_due:%d %b %Y %H:%M}" if old_due else ""
    session.add(
        Comment(
            card_id=card.id,
            author=SYSTEM_ACTOR,
            body=(
                f"When changed from {plural_days(old_days)} to {plural_days(card.when_days)}"
                f"{by}. Due date moved{old_text} to {card.due_at:%d %b %Y %H:%M} UTC."
            ),
            source=source,
            actor=actor,
            created_at=clock.now(),
        )
    )


def run_overdue_check(session: Session, now: datetime | None = None) -> list[str]:
    """Move every overdue On Track card into Risk, at the bottom of its column's Risk cell.

    Returns the keys of the cards it moved. Commits only if it moved something.
    """
    now = now or clock.now()
    overdue = select(Card.id).where(
        Card.due_at.is_not(None),
        Card.due_at < now,
        Card.column != BoardColumn.deployed,
        Card.lane == Lane.on_track,
    )
    if not session.scalars(overdue.limit(1)).first():
        return []

    board = lock_board(session)
    moved: list[str] = []
    # Re-read under the board lock: another request may have moved these cards meanwhile.
    for card_id in session.scalars(overdue.order_by(Card.due_at, Card.number)).all():
        card = session.get(Card, card_id, populate_existing=True, with_for_update=True)
        if card is None or not is_overdue(card, now) or card.lane != Lane.on_track:
            continue
        shift_positions(
            session, board.id, card.column, card.lane, from_position=card.position + 1, by=-1
        )
        card.position = cell_size(session, board.id, card.column, Lane.risk)
        apply_transition(
            session,
            card,
            card.column,
            Lane.risk,
            now=now,
            source=ChangeSource.system,
            actor=SYSTEM_ACTOR,
            reason=overdue_reason(card),
            risk_source=RiskSource.auto,
        )
        card.version += 1
        session.flush()
        moved.append(card.key)
    session.commit()
    if moved:
        logger.info("Overdue check moved %s into Risk", ", ".join(moved))
    return moved
