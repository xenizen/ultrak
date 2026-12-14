import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models import BoardColumn, Lane


class CardSummary(BaseModel):
    """What the board shows for each card."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    hero: str
    column: BoardColumn
    lane: Lane
    position: int
    blocked: bool
    when_days: int
    due_at: datetime | None
    deployed_at: datetime | None


class ColumnOut(BaseModel):
    column: BoardColumn
    lanes: dict[Lane, list[CardSummary]]


class BoardOut(BaseModel):
    id: uuid.UUID
    name: str
    columns: list[ColumnOut]
