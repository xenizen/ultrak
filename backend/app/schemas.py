import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models import BoardColumn, ChangeSource, Finish, Lane, RiskSource

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
LongText = Annotated[str, StringConstraints(max_length=20_000)]
WhenDays = Annotated[int, Field(ge=1, le=3650, description="Estimate in calendar days")]
Version = Annotated[
    int,
    Field(
        ge=1,
        description="The card version you last saw. If the card has changed since, the "
        "request is refused with version_conflict instead of overwriting the newer change.",
    ),
]


# ---------- Requests ----------


class CardCreate(BaseModel):
    """A new card. It always starts in Planning, On Track, at the bottom of the cell."""

    model_config = ConfigDict(extra="forbid")

    title: Title
    hero: ShortText = ""
    why: LongText = ""
    what: LongText = ""
    how: LongText = ""
    when_days: WhenDays = 1
    however: LongText = ""
    blocked: bool = False


class CardUpdate(BaseModel):
    """Edit a card's own fields. Column, lane and position change only through a move;
    timestamps, key and source are set by the server."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    hero: ShortText | None = None
    why: LongText | None = None
    what: LongText | None = None
    how: LongText | None = None
    when_days: WhenDays | None = None
    however: LongText | None = None
    blocked: bool | None = None
    version: Version | None = None


class MoveRequest(BaseModel):
    """Move a card to a cell (column and lane) and a place in that cell.

    A move from On Track into Risk needs a reason. Reaching Deployed ends a risk, so a card
    moved from Risk into Deployed lands in Deployed, On Track.
    """

    model_config = ConfigDict(extra="forbid")

    column: BoardColumn
    lane: Lane
    position: Annotated[
        int | None,
        Field(ge=0, description="Index in the target cell, 0 at the top. Omit for the bottom."),
    ] = None
    reason: Annotated[
        str | None,
        Field(
            max_length=500,
            description="Why the card is at risk. Required when moving from On Track into Risk.",
        ),
    ] = None
    version: Version | None = None


class CommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
    author: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=100),
        Field(description="Name shown on the note. Defaults to the X-UltraK-Actor header."),
    ] = None


# ---------- Responses ----------


class CardSummary(BaseModel):
    """What the board shows for each card."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    title: str
    hero: str
    column: BoardColumn
    lane: Lane
    position: int
    blocked: bool
    when_days: int
    due_at: datetime | None = Field(
        description="When the countdown ends: first entry to Working + when_days days"
    )
    deployed_at: datetime | None
    finish: Finish | None = Field(
        description="For a card in Deployed with a countdown: early (a day or more before "
        "the due date), on_time or late"
    )
    days_early: int | None = Field(description="Whole days deployed before the due date")
    version: int
    comment_count: int = 0


class ColumnOut(BaseModel):
    column: BoardColumn
    lanes: dict[Lane, list[CardSummary]]


class BoardOut(BaseModel):
    id: uuid.UUID
    name: str
    columns: list[ColumnOut]


class CardOut(CardSummary):
    """Every field of a card."""

    board_id: uuid.UUID
    why: str
    what: str
    how: str
    however: str
    source: ChangeSource
    working_started_at: datetime | None
    left_planning_at: datetime | None
    left_working_at: datetime | None
    left_reviewing_at: datetime | None
    left_deployed_at: datetime | None
    risk_marked_at: datetime | None
    risk_ended_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MoveResult(CardOut):
    """The moved card. early_finish is true when this move deployed it a day or more early,
    so the board can celebrate."""

    early_finish: bool = False


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author: str
    body: str
    source: ChangeSource
    actor: str
    created_at: datetime


class MoveOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    from_column: BoardColumn
    to_column: BoardColumn
    from_lane: Lane
    to_lane: Lane
    moved_at: datetime
    source: ChangeSource
    actor: str


class RiskPeriodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reason: str
    source: RiskSource
    actor: str
    marked_at: datetime
    ended_at: datetime | None


class CardDetail(CardOut):
    """One card with its notes, move history and risk history (oldest first)."""

    comments: list[CommentOut]
    moves: list[MoveOut]
    risk_periods: list[RiskPeriodOut]


class ErrorOut(BaseModel):
    code: str = Field(description="Stable machine-readable code, such as version_conflict")
    message: str = Field(description="A plain sentence saying what went wrong")
