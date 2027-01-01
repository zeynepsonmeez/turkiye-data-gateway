"""The application's database role can change rows but not the schema."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError

from app.db_roles import ensure_app_role

pytestmark = pytest.mark.integration

ROLE = "gateway_app_test"
PASSWORD = "a test password with a ' quote and a \\ backslash"


@pytest.fixture
def app_engine(engine, session_factory):
    # session_factory empties the tables, so each test starts from a clean database.
    database = make_url(str(engine.url))
    with engine.begin() as connection:
        ensure_app_role(connection, ROLE, PASSWORD, database.database)
    app = create_engine(database.set(username=ROLE, password=PASSWORD))
    yield app
    app.dispose()
    with engine.begin() as connection:
        connection.execute(text(f"DROP OWNED BY {ROLE}"))
        connection.execute(text(f"DROP ROLE {ROLE}"))


def test_the_role_reads_and_writes_rows(app_engine) -> None:
    with app_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO users (email, password_hash) VALUES ('ada@example.com', 'x')")
        )
        assert connection.execute(text("SELECT count(*) FROM users")).scalar() == 1
        connection.execute(text("UPDATE users SET is_active = false"))
        connection.execute(text("DELETE FROM users"))


def test_the_role_has_no_special_attributes(app_engine) -> None:
    with app_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls"
                " FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
    assert not any(row)


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE attacker (id int)",
        "DROP TABLE users",
        "ALTER TABLE users ADD COLUMN is_admin boolean",
        "TRUNCATE users",
        "UPDATE alembic_version SET version_num = '0000'",
        "CREATE ROLE intruder",
        "COPY users TO PROGRAM 'id'",
    ],
)
def test_the_role_cannot_change_the_schema_or_the_server(app_engine, statement) -> None:
    with pytest.raises(ProgrammingError, match="permission denied|must be"):
        with app_engine.begin() as connection:
            connection.execute(text(statement))


def test_running_it_again_keeps_the_role_working(engine, app_engine) -> None:
    database = make_url(str(engine.url)).database
    with engine.begin() as connection:
        ensure_app_role(connection, ROLE, PASSWORD, database)
    with app_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM fx_rates")).scalar() == 0
