"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-14

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "boards",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_boards")),
    )
    op.create_table(
        "cards",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("board_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("hero", sa.Text(), server_default="", nullable=False),
        sa.Column("why", sa.Text(), server_default="", nullable=False),
        sa.Column("what", sa.Text(), server_default="", nullable=False),
        sa.Column("how", sa.Text(), server_default="", nullable=False),
        sa.Column("when_days", sa.Integer(), server_default="1", nullable=False),
        sa.Column("however", sa.Text(), server_default="", nullable=False),
        sa.Column("blocked", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "column",
            sa.Enum("planning", "working", "reviewing", "deployed", name="board_column"),
            server_default="planning",
            nullable=False,
        ),
        sa.Column(
            "lane",
            sa.Enum("on_track", "risk", name="board_lane"),
            server_default="on_track",
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("working_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_planning_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_working_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_reviewing_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("risk_marked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("risk_ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_cards_position_non_negative")),
        sa.CheckConstraint("when_days >= 1", name=op.f("ck_cards_when_days_positive")),
        sa.ForeignKeyConstraint(
            ["board_id"], ["boards.id"], name=op.f("fk_cards_board_id_boards"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cards")),
    )
    op.create_index(
        "ix_cards_board_cell", "cards", ["board_id", "column", "lane", "position"], unique=False
    )
    op.create_table(
        "card_moves",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("card_id", sa.UUID(), nullable=False),
        sa.Column(
            "from_column",
            sa.Enum("planning", "working", "reviewing", "deployed", name="board_column"),
            nullable=False,
        ),
        sa.Column(
            "to_column",
            sa.Enum("planning", "working", "reviewing", "deployed", name="board_column"),
            nullable=False,
        ),
        sa.Column("from_lane", sa.Enum("on_track", "risk", name="board_lane"), nullable=False),
        sa.Column("to_lane", sa.Enum("on_track", "risk", name="board_lane"), nullable=False),
        sa.Column(
            "moved_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("source", sa.Enum("user", "auto", name="move_source"), nullable=False),
        sa.ForeignKeyConstraint(
            ["card_id"], ["cards.id"], name=op.f("fk_card_moves_card_id_cards"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_card_moves")),
    )
    op.create_index(op.f("ix_card_moves_card_id"), "card_moves", ["card_id"], unique=False)
    op.create_table(
        "comments",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("card_id", sa.UUID(), nullable=False),
        sa.Column("author", sa.Text(), server_default="", nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["card_id"], ["cards.id"], name=op.f("fk_comments_card_id_cards"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comments")),
    )
    op.create_index(op.f("ix_comments_card_id"), "comments", ["card_id"], unique=False)
    op.create_table(
        "risk_periods",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("card_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source", sa.Enum("manual", "auto", name="risk_source"), nullable=False),
        sa.Column(
            "marked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["card_id"],
            ["cards.id"],
            name=op.f("fk_risk_periods_card_id_cards"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_periods")),
    )
    op.create_index(op.f("ix_risk_periods_card_id"), "risk_periods", ["card_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_risk_periods_card_id"), table_name="risk_periods")
    op.drop_table("risk_periods")
    op.drop_index(op.f("ix_comments_card_id"), table_name="comments")
    op.drop_table("comments")
    op.drop_index(op.f("ix_card_moves_card_id"), table_name="card_moves")
    op.drop_table("card_moves")
    op.drop_index("ix_cards_board_cell", table_name="cards")
    op.drop_table("cards")
    op.drop_table("boards")
    for enum_name in ("risk_source", "move_source", "board_lane", "board_column"):
        sa.Enum(name=enum_name).drop(op.get_bind(), checkfirst=True)
