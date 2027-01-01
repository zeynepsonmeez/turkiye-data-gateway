from functools import lru_cache

from redis import Redis

from app.config import get_settings


@lru_cache
def get_redis() -> Redis:
    """Rate limits, cache versions, locks and the task queue: never evicted."""
    return Redis.from_url(get_settings().redis_url, decode_responses=True)


@lru_cache
def get_cache_redis() -> Redis:
    """Response cache entries: may be evicted under memory pressure."""
    return Redis.from_url(get_settings().cache_redis, decode_responses=True)
