"""Database schema for UltraK v1.

Timestamps that the board rules depend on (column exits, risk periods, due dates)
are written only by the server, from app.clock, through the move endpoint and the
overdue check in app.rules. They have no defaults here other than created_at and updated_at.

Every change records its source (web, api, claude or system) and the actor who made it,
so people and agents can see who changed what.
"""

import enum
import uuid
from datetime import datetime, timedelta

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Sequence,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Fixed id of the single board seeded in v1. Multi-board support arrives in Phase 5.
DEFAULT_BOARD_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class BoardColumn(enum.StrEnum):
    planning = "planning"
    working = "working"
    reviewing = "reviewing"
    deployed = "deployed"


class Lane(enum.StrEnum):
    on_track = "on_track"
    risk = "risk"


class ChangeSource(enum.StrEnum):
    """Where a change came from. system is the server itself, such as the overdue job."""

    web = "web"
    api = "api"
    claude = "claude"
    system = "system"


class Finish(enum.StrEnum):
    """How a deployed card finished against its due date."""

    early = "early"  # at least one whole day before the due date
    on_time = "on_time"  # on or before the due date, less than a day early
    late = "late"


class RiskSource(enum.StrEnum):
    manual = "manual"
    auto = "auto"


def _pg_enum(enum_cls: type[enum.Enum], name: str) -> Enum:
    return Enum(enum_cls, name=name, values_callable=lambda e: [m.value for m in e])


board_column_enum = _pg_enum(BoardColumn, "board_column")
lane_enum = _pg_enum(Lane, "board_lane")
change_source_enum = _pg_enum(ChangeSource, "change_source")
risk_source_enum = _pg_enum(RiskSource, "risk_source")

TZ = DateTime(timezone=True)

# Numbers behind the readable card keys (UK-1, UK-2, ...). Never reused after a delete.
card_number_seq = Sequence("card_number_seq")
CARD_KEY_PREFIX = "UK-"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )


class Board(Base):
    __tablename__ = "boards"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())

    cards: Mapped[list["Card"]] = relationship(back_populates="board")


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (
        CheckConstraint("when_days >= 1", name="when_days_positive"),
        CheckConstraint("position >= 0", name="position_non_negative"),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("ix_cards_board_cell", "board_id", "column", "lane", "position"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # Short readable id: number comes from a sequence, key is "UK-<number>".
    number: Mapped[int] = mapped_column(
        Integer,
        card_number_seq,
        server_default=card_number_seq.next_value(),
        nullable=False,
        unique=True,
    )
    key: Mapped[str] = mapped_column(
        Text,
        Computed(f"'{CARD_KEY_PREFIX}' || number", persisted=True),
        nullable=False,
        unique=True,
    )
    board_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("boards.id", ondelete="CASCADE"), nullable=False
    )

    # Editable fields
    title: Mapped[str] = mapped_column(Text, nullable=False)
    hero: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    why: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    what: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    how: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    when_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    however: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    blocked: Mapped[bool] = mapped_column(nullable=False, server_default="false")

    # Changed only through the move endpoint
    column: Mapped[BoardColumn] = mapped_column(
        board_column_enum, nullable=False, server_default=BoardColumn.planning.value
    )
    lane: Mapped[Lane] = mapped_column(
        lane_enum, nullable=False, server_default=Lane.on_track.value
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    # Who created the card, and an edit counter for optimistic concurrency: a write
    # that names an older version is refused, so no one silently overwrites a newer change.
    source: Mapped[ChangeSource] = mapped_column(
        change_source_enum, nullable=False, server_default=ChangeSource.api.value
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    # Server-stamped, never editable
    working_started_at: Mapped[datetime | None] = mapped_column(TZ)
    due_at: Mapped[datetime | None] = mapped_column(TZ)
    left_planning_at: Mapped[datetime | None] = mapped_column(TZ)
    left_working_at: Mapped[datetime | None] = mapped_column(TZ)
    left_reviewing_at: Mapped[datetime | None] = mapped_column(TZ)
    left_deployed_at: Mapped[datetime | None] = mapped_column(TZ)
    deployed_at: Mapped[datetime | None] = mapped_column(TZ)
    risk_marked_at: Mapped[datetime | None] = mapped_column(TZ)
    risk_ended_at: Mapped[datetime | None] = mapped_column(TZ)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        TZ, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    board: Mapped[Board] = relationship(back_populates="cards")

    @property
    def finish(self) -> Finish | None:
        """early, on_time or late for a card in Deployed that had a countdown, else None."""
        if self.column != BoardColumn.deployed or self.deployed_at is None or self.due_at is None:
            return None
        if self.deployed_at > self.due_at:
            return Finish.late
        return Finish.early if self.days_early else Finish.on_time

    @property
    def days_early(self) -> int | None:
        """Whole days between deploying and the due date, for a card that finished in time."""
        if self.column != BoardColumn.deployed or self.deployed_at is None or self.due_at is None:
            return None
        if self.deployed_at > self.due_at:
            return None
        return (self.due_at - self.deployed_at) // timedelta(days=1)

    moves: Mapped[list["CardMove"]] = relationship(
        back_populates="card", cascade="all, delete-orphan", order_by="CardMove.moved_at"
    )
    risk_periods: Mapped[list["RiskPeriod"]] = relationship(
        back_populates="card", cascade="all, delete-orphan", order_by="RiskPeriod.marked_at"
    )
    comments: Mapped[list["Comment"]] = relationship(
        back_populates="card", cascade="all, delete-orphan", order_by="Comment.created_at"
    )


class CardMove(Base):
    __tablename__ = "card_moves"

    id: Mapped[uuid.UUID] = _uuid_pk()
    card_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_column: Mapped[BoardColumn] = mapped_column(board_column_enum, nullable=False)
    to_column: Mapped[BoardColumn] = mapped_column(board_column_enum, nullable=False)
    from_lane: Mapped[Lane] = mapped_column(lane_enum, nullable=False)
    to_lane: Mapped[Lane] = mapped_column(lane_enum, nullable=False)
    moved_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())
    source: Mapped[ChangeSource] = mapped_column(change_source_enum, nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    card: Mapped[Card] = relationship(back_populates="moves")


class RiskPeriod(Base):
    __tablename__ = "risk_periods"

    id: Mapped[uuid.UUID] = _uuid_pk()
    card_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[RiskSource] = mapped_column(risk_source_enum, nullable=False)
    actor: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    marked_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(TZ)

    card: Mapped[Card] = relationship(back_populates="risk_periods")


class Comment(Base):
    __tablename__ = "comments"

    id: Mapped[uuid.UUID] = _uuid_pk()
    card_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[ChangeSource] = mapped_column(
        change_source_enum, nullable=False, server_default=ChangeSource.api.value
    )
    actor: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())

    card: Mapped[Card] = relationship(back_populates="comments")


class TokenScope(enum.StrEnum):
    """What an API token may do. Reading never changes the board; delete is separate from
    write so an agent can be trusted with edits but not with removing cards."""

    read = "read"  # board, cards, search, summary, activity
    write = "write"  # create, edit, move, comment
    delete = "delete"  # delete cards


class ApiToken(Base):
    """A personal access token for scripts and agents such as Claude.

    Only a SHA-256 hash of the token is stored; the token itself is shown once, when it
    is created. Changes made with a token record the token's source and name.
    """

    __tablename__ = "api_tokens"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # First characters of the token, such as "uk_3fA9", so people can tell tokens apart.
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    # Recorded on every change made with this token: api for scripts, claude for Claude.
    source: Mapped[ChangeSource] = mapped_column(change_source_enum, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZ, nullable=False, server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(TZ)
    last_used_at: Mapped[datetime | None] = mapped_column(TZ)
    revoked_at: Mapped[datetime | None] = mapped_column(TZ)
