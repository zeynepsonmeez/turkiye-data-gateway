import os
from collections.abc import Mapping
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholders from .env.example and the defaults below; a production server must not
# start with them.
EXAMPLE_SECRETS = ("change-me", "gateway:gateway@")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "local"
    database_url: str = "postgresql+psycopg://gateway:gateway@localhost:5432/gateway"
    # Two Redis instances with different eviction policies. REDIS_URL holds what must not
    # be lost: rate limit counters, cache versions, the task queue (noeviction).
    # CACHE_REDIS_URL holds response cache entries, which may be evicted (allkeys-lru).
    redis_url: str = "redis://localhost:6379/0"
    cache_redis_url: str | None = None

    # Turn the Redis response cache off, e.g. to measure what it saves (see loadtest/).
    response_cache_enabled: bool = True

    # Rate limits (sliding window). Anonymous clients are identified by IP address.
    anonymous_per_minute: int = 60
    api_key_per_minute: int = 600
    api_key_per_day: int = 10_000
    auth_per_minute: int = 10
    account_per_minute: int = 60
    invalid_key_per_minute: int = 10

    # Accounts and credentials.
    session_hours: int = 12
    max_api_keys_per_user: int = 10
    lockout_after_failures: int = 10
    lockout_minutes: int = 15

    @property
    def cache_redis(self) -> str:
        return self.cache_redis_url or self.redis_url

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


# Passwords the containers read directly (docker-compose.yml): the database server's,
# Redis's and the application role's. Each also ends up in a URL checked above, but only
# if the operator kept them consistent, so they are checked on their own as well.
PASSWORD_VARIABLES = ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "APP_DB_PASSWORD")


def refuse_example_secrets(settings: Settings, environ: Mapping[str, str] = os.environ) -> None:
    """Stops a production process that still uses a placeholder password.

    A plain error on purpose: a pydantic validation error would print the settings it
    was given, and with them the real passwords, into the log.
    """
    if not settings.is_production:
        return
    for name in ("database_url", "redis_url", "cache_redis_url"):
        if any(example in (getattr(settings, name) or "") for example in EXAMPLE_SECRETS):
            raise RuntimeError(f"{name.upper()} still has an example password; see .env.example")
    for name in PASSWORD_VARIABLES:
        if "change-me" in environ.get(name, ""):
            raise RuntimeError(f"{name} is still the example password; see .env.example")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    refuse_example_secrets(settings)
    return settings
