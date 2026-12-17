"""card keys, change sources, actors and versions

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14

Adds the fields that let people and agents (such as Claude) work on the board safely:

- cards.number and cards.key: a short readable id like UK-42.
- cards.version: goes up on every edit; a write naming an older version is refused.
- source (web, api, claude, system) on cards, comments and card_moves, and actor on
  card_moves, comments and risk_periods, so every change shows who or what made it.

card_moves.source used to be user or auto. It now uses the shared change_source type:
existing user moves become web, and auto moves become system.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHANGE_SOURCES = ("web", "api", "claude", "system")


def upgrade() -> None:
    change_source = postgresql.ENUM(*CHANGE_SOURCES, name="change_source")
    change_source.create(op.get_bind())
    change_source_col = postgresql.ENUM(*CHANGE_SOURCES, name="change_source", create_type=False)

    # Readable keys. Existing cards get numbers in creation order.
    op.execute(sa.schema.CreateSequence(sa.Sequence("card_number_seq")))
    op.add_column("cards", sa.Column("number", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE cards SET number = numbered.n FROM ("
        " SELECT id, nextval('card_number_seq') AS n FROM ("
        "  SELECT id FROM cards ORDER BY created_at, id) ordered"
        ") numbered WHERE cards.id = numbered.id"
    )
    op.alter_column(
        "cards",
        "number",
        nullable=False,
        server_default=sa.text("nextval('card_number_seq'::regclass)"),
    )
    op.execute("ALTER SEQUENCE card_number_seq OWNED BY cards.number")
    op.create_unique_constraint(op.f("uq_cards_number"), "cards", ["number"])
    op.add_column(
        "cards",
        sa.Column(
            "key",
            sa.Text(),
            sa.Computed("'UK-' || number", persisted=True),
            nullable=False,
        ),
    )
    op.create_unique_constraint(op.f("uq_cards_key"), "cards", ["key"])

    op.add_column(
        "cards",
        sa.Column("source", change_source_col, server_default="api", nullable=False),
    )
    op.add_column("cards", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.create_check_constraint(op.f("ck_cards_version_positive"), "cards", "version >= 1")

    # card_moves.source: user/auto -> change_source.
    op.execute(
        "ALTER TABLE card_moves ALTER COLUMN source TYPE change_source USING "
        "(CASE source::text WHEN 'user' THEN 'web' ELSE 'system' END)::change_source"
    )
    sa.Enum(name="move_source").drop(op.get_bind())

    op.add_column("card_moves", sa.Column("actor", sa.Text(), server_default="", nullable=False))
    op.add_column("risk_periods", sa.Column("actor", sa.Text(), server_default="", nullable=False))
    op.add_column(
        "comments",
        sa.Column("source", change_source_col, server_default="api", nullable=False),
    )
    op.add_column("comments", sa.Column("actor", sa.Text(), server_default="", nullable=False))


def downgrade() -> None:
    op.drop_column("comments", "actor")
    op.drop_column("comments", "source")
    op.drop_column("risk_periods", "actor")
    op.drop_column("card_moves", "actor")

    move_source = postgresql.ENUM("user", "auto", name="move_source")
    move_source.create(op.get_bind())
    op.execute(
        "ALTER TABLE card_moves ALTER COLUMN source TYPE move_source USING "
        "(CASE source::text WHEN 'system' THEN 'auto' ELSE 'user' END)::move_source"
    )

    op.drop_constraint(op.f("ck_cards_version_positive"), "cards", type_="check")
    op.drop_column("cards", "version")
    op.drop_column("cards", "source")
    op.drop_constraint(op.f("uq_cards_key"), "cards", type_="unique")
    op.drop_column("cards", "key")
    op.drop_constraint(op.f("uq_cards_number"), "cards", type_="unique")
    op.drop_column("cards", "number")  # drops the owned sequence too
    sa.Enum(name="change_source").drop(op.get_bind())
