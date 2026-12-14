"""Test setup.

Tests run against a real PostgreSQL database named by DATABASE_URL. The schema is
rebuilt from the Alembic migrations at the start of each run, so the tests also
prove that the migrations work from an empty database and back.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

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
