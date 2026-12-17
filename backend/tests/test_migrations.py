from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.db import engine


def test_0003_numbers_existing_cards_and_maps_move_sources(alembic_config: Config) -> None:
    command.downgrade(alembic_config, "0002")
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO cards (id, board_id, title, created_at) VALUES "
                    "('00000000-0000-4000-8000-0000000000a1', "
                    " '00000000-0000-4000-8000-000000000001', 'Older', now() - interval '1 day'),"
                    "('00000000-0000-4000-8000-0000000000a2', "
                    " '00000000-0000-4000-8000-000000000001', 'Newer', now())"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO card_moves (card_id, from_column, to_column, from_lane, "
                    "to_lane, source) VALUES "
                    "('00000000-0000-4000-8000-0000000000a1', 'planning', 'working', "
                    " 'on_track', 'on_track', 'user'),"
                    "('00000000-0000-4000-8000-0000000000a1', 'working', 'working', "
                    " 'on_track', 'risk', 'auto')"
                )
            )
        command.upgrade(alembic_config, "head")

        with engine.connect() as conn:
            keys = conn.execute(text("SELECT title, key, version FROM cards ORDER BY number"))
            assert [tuple(r) for r in keys] == [("Older", "UK-1", 1), ("Newer", "UK-2", 1)]
            sources = conn.execute(text("SELECT source::text FROM card_moves ORDER BY to_lane"))
            assert sorted(r[0] for r in sources) == ["system", "web"]
            next_number = conn.execute(text("SELECT nextval('card_number_seq')")).scalar()
            assert next_number == 3
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM cards"))
        command.upgrade(alembic_config, "head")
