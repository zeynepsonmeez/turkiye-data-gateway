import pytest

from app.config import Settings, refuse_example_secrets

SAFE_DB = "postgresql+psycopg://gateway:9f3c1a7e5b2d@db:5432/gateway"
SAFE_REDIS = "redis://:4e8a0c6f2b1d@redis:6379/0"


@pytest.mark.parametrize(
    ("database_url", "redis_url", "field"),
    [
        ("postgresql+psycopg://gateway:change-me-db@db:5432/gateway", SAFE_REDIS, "DATABASE_URL"),
        (SAFE_DB, "redis://:change-me-redis@redis:6379/0", "REDIS_URL"),
        # The built-in default, used when DATABASE_URL is not set at all.
        ("postgresql+psycopg://gateway:gateway@localhost:5432/gateway", SAFE_REDIS, "DATABASE_URL"),
    ],
)
def test_production_refuses_example_passwords(database_url, redis_url, field) -> None:
    settings = Settings(
        _env_file=None, environment="production", database_url=database_url, redis_url=redis_url
    )
    with pytest.raises(RuntimeError, match=f"{field} still has an example password") as error:
        refuse_example_secrets(settings)
    # The error must not carry the settings, or the real passwords would reach the log.
    assert SAFE_DB not in str(error.value)
    assert SAFE_REDIS not in str(error.value)


def test_production_starts_with_real_passwords() -> None:
    settings = Settings(
        _env_file=None, environment="production", database_url=SAFE_DB, redis_url=SAFE_REDIS
    )
    refuse_example_secrets(settings)


def test_local_development_may_use_the_examples() -> None:
    settings = Settings(
        _env_file=None, database_url="postgresql+psycopg://gateway:change-me-db@db/x"
    )
    assert not settings.is_production
