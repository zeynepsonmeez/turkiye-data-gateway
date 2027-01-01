from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholders from .env.example and the defaults below; a production server must not
# start with them.
EXAMPLE_SECRETS = ("change-me", "gateway:gateway@")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "local"
    database_url: str = "postgresql+psycopg://gateway:gateway@localhost:5432/gateway"
    redis_url: str = "redis://localhost:6379/0"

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
    def is_production(self) -> bool:
        return self.environment == "production"


def refuse_example_secrets(settings: Settings) -> None:
    """Stops a production process that still uses a placeholder password.

    A plain error on purpose: a pydantic validation error would print the settings it
    was given, and with them the real passwords, into the log.
    """
    if not settings.is_production:
        return
    for name in ("database_url", "redis_url"):
        if any(example in getattr(settings, name) for example in EXAMPLE_SECRETS):
            raise RuntimeError(f"{name.upper()} still has an example password; see .env.example")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    refuse_example_secrets(settings)
    return settings
