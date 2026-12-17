"""Read-only views that let an agent (or a person) answer questions in one call.

- GET /api/cards: search and filter cards.
- GET /api/board/summary: counts per cell plus the cards that need attention.
- GET /api/activity: every change in order, to catch up on what happened since a time.
"""

from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session

from app import clock, rules
from app.auth import require_access
from app.db import get_session
from app.models import (
    BoardColumn,
    Card,
    CardMove,
    ChangeSource,
    Comment,
    Finish,
    Lane,
    RiskPeriod,
)
from app.schemas import CardSummary

SessionDep = Annotated[Session, Depends(get_session)]

router = APIRouter(prefix="/api", tags=["views"], dependencies=[Depends(require_access)])

DUE_SOON = timedelta(days=2)


def summaries(session: Session, cards: list[Card]) -> list[CardSummary]:
    counts = dict(
        session.execute(
            select(Comment.card_id, func.count())
            .where(Comment.card_id.in_([c.id for c in cards]))
            .group_by(Comment.card_id)
        ).all()
    )
    out = []
    for card in cards:
        summary = CardSummary.model_validate(card)
        summary.comment_count = counts.get(card.id, 0)
        out.append(summary)
    return out


# ---------- search ----------


@router.get("/cards")
def search_cards(
    session: SessionDep,
    q: Annotated[
        str | None,
        Query(max_length=200, description="Words in the key, title, hero, why, what or how"),
    ] = None,
    column: BoardColumn | None = None,
    lane: Lane | None = None,
    hero: Annotated[str | None, Query(max_length=200, description="Exact hero name")] = None,
    blocked: bool | None = None,
    overdue: Annotated[bool | None, Query(description="Past the due date and not Deployed")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[CardSummary]:
    """Find cards. Every filter is optional; with none, this lists the board in order."""
    rules.run_overdue_check(session)
    now = clock.now()
    query = select(Card)
    if q:
        for word in q.split():
            pattern = f"%{word}%"
            query = query.where(
                or_(
                    Card.key.ilike(pattern),
                    Card.title.ilike(pattern),
                    Card.hero.ilike(pattern),
                    Card.why.ilike(pattern),
                    Card.what.ilike(pattern),
                    Card.how.ilike(pattern),
                )
            )
    if column is not None:
        query = query.where(Card.column == column)
    if lane is not None:
        query = query.where(Card.lane == lane)
    if hero is not None:
        query = query.where(func.lower(Card.hero) == hero.strip().lower())
    if blocked is not None:
        query = query.where(Card.blocked.is_(blocked))
    if overdue is not None:
        is_overdue = (
            Card.due_at.is_not(None) & (Card.column != BoardColumn.deployed) & (Card.due_at < now)
        )
        query = query.where(is_overdue if overdue else ~is_overdue)
    column_order = {c: i for i, c in enumerate(BoardColumn)}
    cards = sorted(
        session.scalars(query).all(),
        key=lambda c: (column_order[c.column], c.lane != Lane.on_track, c.position, c.number),
    )[:limit]
    return summaries(session, cards)


# ---------- summary ----------


class CellCount(BaseModel):
    column: BoardColumn
    lane: Lane
    count: int


class AttentionCard(BaseModel):
    key: str
    title: str
    hero: str
    column: BoardColumn
    lane: Lane
    due_at: datetime | None
    note: str = Field(description="Why the card is listed, in a few words")


class BoardSummary(BaseModel):
    as_of: datetime
    total: int
    cells: list[CellCount]
    at_risk: list[AttentionCard] = Field(description="Cards in the Risk lane, with the reason")
    blocked: list[AttentionCard]
    due_soon: list[AttentionCard] = Field(description="Due within 2 days, not yet Deployed")
    finished_early: list[AttentionCard] = Field(description="Deployed a day or more early")


def _days(delta: timedelta) -> int:
    return max(0, int(delta / timedelta(days=1)))


@router.get("/board/summary")
def board_summary(session: SessionDep) -> BoardSummary:
    """A compact picture of the board: counts per cell and the cards that need attention."""
    rules.run_overdue_check(session)
    now = clock.now()
    cards = session.scalars(select(Card).order_by(Card.position, Card.number)).all()
    open_risks = {
        p.card_id: p.reason
        for p in session.scalars(select(RiskPeriod).where(RiskPeriod.ended_at.is_(None)))
    }

    def item(card: Card, note: str) -> AttentionCard:
        return AttentionCard(
            key=card.key,
            title=card.title,
            hero=card.hero,
            column=card.column,
            lane=card.lane,
            due_at=card.due_at,
            note=note,
        )

    counts = {(c, lane): 0 for c in BoardColumn for lane in Lane}
    at_risk, blocked, due_soon, early = [], [], [], []
    for card in cards:
        counts[(card.column, card.lane)] += 1
        if card.lane == Lane.risk:
            at_risk.append(item(card, open_risks.get(card.id, "At risk")))
        if card.blocked:
            blocked.append(item(card, "Blocked"))
        if (
            card.column != BoardColumn.deployed
            and card.due_at is not None
            and now <= card.due_at <= now + DUE_SOON
        ):
            hours = (card.due_at - now) / timedelta(hours=1)
            due_soon.append(item(card, f"Due in {hours:.0f} hours"))
        if card.finish == Finish.early:
            early.append(item(card, f"{rules.plural_days(card.days_early or 0)} early"))
    return BoardSummary(
        as_of=now,
        total=len(cards),
        cells=[CellCount(column=c, lane=lane, count=n) for (c, lane), n in counts.items()],
        at_risk=at_risk,
        blocked=blocked,
        due_soon=due_soon,
        finished_early=early,
    )


# ---------- activity ----------

ActivityType = Literal["card_created", "card_moved", "comment_added", "risk_marked", "risk_ended"]


class ActivityItem(BaseModel):
    at: datetime
    type: ActivityType
    card_id: str
    card_key: str
    card_title: str
    source: ChangeSource | None
    actor: str
    detail: str


@router.get("/activity")
def activity(
    session: SessionDep,
    since: Annotated[
        datetime | None,
        Query(description="Only changes after this time (ISO 8601). Omit for the latest."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[ActivityItem]:
    """Changes to the board, oldest first: cards created, moves, notes, and risks marked or
    ended. With `since`, the first `limit` changes after that time; without it, the latest
    `limit` changes. Card edits and deletions are not listed yet."""
    items: list[ActivityItem] = []

    def after(column):
        return column > since if since is not None else true()

    def newest(column):
        return column.asc() if since is not None else column.desc()

    for card in session.scalars(
        select(Card).where(after(Card.created_at)).order_by(newest(Card.created_at)).limit(limit)
    ):
        items.append(
            ActivityItem(
                at=card.created_at,
                type="card_created",
                card_id=str(card.id),
                card_key=card.key,
                card_title=card.title,
                source=card.source,
                actor="",
                detail=f"Created in {card.column.value}",
            )
        )
    for move, card in session.execute(
        select(CardMove, Card)
        .join(Card, Card.id == CardMove.card_id)
        .where(after(CardMove.moved_at))
        .order_by(newest(CardMove.moved_at))
        .limit(limit)
    ):
        items.append(
            ActivityItem(
                at=move.moved_at,
                type="card_moved",
                card_id=str(card.id),
                card_key=card.key,
                card_title=card.title,
                source=move.source,
                actor=move.actor,
                detail=f"{move.from_column.value}/{move.from_lane.value} -> "
                f"{move.to_column.value}/{move.to_lane.value}",
            )
        )
    for comment, card in session.execute(
        select(Comment, Card)
        .join(Card, Card.id == Comment.card_id)
        .where(after(Comment.created_at))
        .order_by(newest(Comment.created_at))
        .limit(limit)
    ):
        items.append(
            ActivityItem(
                at=comment.created_at,
                type="comment_added",
                card_id=str(card.id),
                card_key=card.key,
                card_title=card.title,
                source=comment.source,
                actor=comment.actor or comment.author,
                detail=comment.body[:280],
            )
        )
    for period, card in session.execute(
        select(RiskPeriod, Card)
        .join(Card, Card.id == RiskPeriod.card_id)
        .where(after(RiskPeriod.marked_at))
        .order_by(newest(RiskPeriod.marked_at))
        .limit(limit)
    ):
        items.append(
            ActivityItem(
                at=period.marked_at,
                type="risk_marked",
                card_id=str(card.id),
                card_key=card.key,
                card_title=card.title,
                source=None,
                actor=period.actor,
                detail=f"{period.source.value}: {period.reason}",
            )
        )
    for period, card in session.execute(
        select(RiskPeriod, Card)
        .join(Card, Card.id == RiskPeriod.card_id)
        .where(RiskPeriod.ended_at.is_not(None), after(RiskPeriod.ended_at))
        .order_by(newest(RiskPeriod.ended_at))
        .limit(limit)
    ):
        items.append(
            ActivityItem(
                at=period.ended_at,
                type="risk_ended",
                card_id=str(card.id),
                card_key=card.key,
                card_title=card.title,
                source=None,
                actor="",
                detail=f"Risk lasted {_hours(period.ended_at - period.marked_at)}",
            )
        )
    items.sort(key=lambda i: i.at)
    return items[:limit] if since is not None else items[-limit:]


def _hours(delta: timedelta) -> str:
    hours = delta / timedelta(hours=1)
    if hours < 48:
        return f"{hours:.0f} hours"
    return rules.plural_days(_days(delta))
