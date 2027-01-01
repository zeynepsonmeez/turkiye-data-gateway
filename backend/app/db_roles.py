"""The database role the application runs as: it can read and write rows, nothing more.

Migrations run as the owner (POSTGRES_USER), which creates the tables and the PostGIS
extension. The API, the worker and the scheduler connect as APP_DB_USER, which cannot
create, alter or drop anything, read other databases, or create roles. An injection or a
bug in the application can then change data, but not the schema or the server.

Run after every migration (the migrate service does); it is idempotent and also applies
the grants to tables added since the last run:

    python -m app.db_roles
"""

import logging
import os

from psycopg import sql
from sqlalchemy import Connection, create_engine, text

from app.config import get_settings

log = logging.getLogger(__name__)

# Privileges only; the role owns nothing and inherits nothing.
ROLE_OPTIONS = "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS"


def ensure_app_role(connection: Connection, role: str, password: str, database: str) -> None:
    exists = connection.execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
    ).scalar()
    verb = "ALTER" if exists else "CREATE"
    # Utility statements cannot take bind parameters; Identifier and Literal quote safely.
    statements = [
        sql.SQL(f"{verb} ROLE {{}} WITH {ROLE_OPTIONS} PASSWORD {{}}").format(
            sql.Identifier(role), sql.Literal(password)
        ),
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(database), sql.Identifier(role)
        ),
        sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role)),
        sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(
            sql.Identifier(role)
        ),
        sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
            sql.Identifier(role)
        ),
        # The migration history is the owner's alone.
        sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON alembic_version FROM {}").format(
            sql.Identifier(role)
        ),
    ]
    raw = connection.connection.dbapi_connection
    with raw.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)
    log.info("database role %s %s", role, "updated" if exists else "created")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    role = os.environ.get("APP_DB_USER", "gateway_app")
    password = os.environ.get("APP_DB_PASSWORD")
    if not password:
        raise SystemExit("APP_DB_PASSWORD is not set; see .env.example")
    engine = create_engine(get_settings().database_url)
    with engine.begin() as connection:
        database = connection.execute(text("SELECT current_database()")).scalar_one()
        ensure_app_role(connection, role, password, database)


if __name__ == "__main__":
    main()
