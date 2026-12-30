"""Test setup.

Tests run against a real PostgreSQL database named by DATABASE_URL. The schema is
rebuilt from the Alembic migrations at the start of each run, so the tests also
prove that the migrations work from an empty database and back.
"""

import os

# Most tests exercise the board itself, so they run with auth off; tests/test_auth.py
# turns it on. Set before the app reads its settings.
os.environ.setdefault("AUTH", "off")

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app import clock
from app.db import SessionLocal
from app.main import app
from app.models import Card

BACKEND_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


@pytest.fixture(scope="session", autouse=True)
def migrated_db(alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


@pytest.fixture
def session() -> Iterator[Session]:
    with SessionLocal() as s:
        yield s
        s.rollback()
        s.execute(delete(Card))
        s.commit()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


class FakeClock:
    """A frozen server clock that tests move forward by hand."""

    def __init__(self, start: datetime) -> None:
        self.now = start
        clock.set_now(start)

    def advance(self, **delta: float) -> datetime:
        self.now += timedelta(**delta)
        clock.set_now(self.now)
        return self.now


@pytest.fixture
def fake_clock() -> Iterator[FakeClock]:
    yield FakeClock(datetime(2026, 12, 1, 9, 0, tzinfo=UTC))
    clock.set_now(None)
