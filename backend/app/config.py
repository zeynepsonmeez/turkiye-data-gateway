from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    return Settings()
