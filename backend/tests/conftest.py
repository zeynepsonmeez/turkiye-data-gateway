"""Integration tests run against a real PostGIS database named by TEST_DATABASE_URL.

The database is created if missing and migrated from scratch once per test session;
tables are truncated before every test. Without the variable, integration tests skip.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.auth.deps import get_rate_limiter
from app.auth.ratelimit import RateLimiter
from app.db import get_session_factory
from app.main import app
from app.models import Base

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
BACKEND = Path(__file__).resolve().parents[1]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if TEST_DATABASE_URL:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL is not set")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


def _create_database_if_missing(url: str) -> None:
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database}
        ).scalar()
        if not exists:
            name = target.database.replace('"', '""')
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    assert TEST_DATABASE_URL
    _create_database_if_missing(TEST_DATABASE_URL)

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.set_main_option("sqlalchemy.url", TEST_DATABASE_URL.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    # Every mapped table, so a new table cannot leak rows between tests.
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def rate_limiter() -> Iterator[RateLimiter]:
    """A fresh in-memory limiter per test, so tests neither need Redis nor share counters."""
    limiter = RateLimiter(fakeredis.FakeRedis())
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    yield limiter
    app.dependency_overrides.pop(get_rate_limiter, None)


def _no_database():
    raise RuntimeError(
        "this test reached the database without the session_factory fixture; "
        "tests must never use the application's DATABASE_URL"
    )


@pytest.fixture(autouse=True)
def no_application_database() -> Iterator[None]:
    """Fixtures that need a database override this with the test database."""
    app.dependency_overrides[get_session_factory] = _no_database
    yield
    app.dependency_overrides.pop(get_session_factory, None)
