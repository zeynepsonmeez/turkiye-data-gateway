"""HTTP side of the cache: ETag, conditional requests and Cache-Control."""

from functools import lru_cache

from fastapi import BackgroundTasks, Request, Response
from redis import Redis

from app.caching.keys import fingerprint
from app.caching.store import CachedBody, CachePolicy, Compute, ResponseCache
from app.config import get_settings


@lru_cache
def get_response_cache() -> ResponseCache:
    # Short socket timeouts: a Redis outage must fail fast and fall back to the database.
    settings = get_settings()
    timeouts = {"socket_timeout": 0.5, "socket_connect_timeout": 0.5}
    return ResponseCache(
        Redis.from_url(settings.cache_redis, **timeouts),
        versions=Redis.from_url(settings.redis_url, **timeouts),
        enabled=settings.response_cache_enabled,
    )


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    tags = [tag.strip() for tag in header.split(",")]
    return "*" in tags or any(tag.removeprefix("W/") == f'"{etag}"' for tag in tags)


def to_response(request: Request, cached: CachedBody, policy: CachePolicy) -> Response:
    headers = {
        "ETag": f'"{cached.etag}"',
        "Cache-Control": (
            f"public, max-age={cached.max_age}, stale-while-revalidate={policy.stale_seconds}"
        ),
        "X-Cache": cached.status.upper(),
    }
    if _etag_matches(request.headers.get("if-none-match"), cached.etag):
        return Response(status_code=304, headers=headers)
    return Response(content=cached.body, media_type="application/json", headers=headers)


def cached_json(
    request: Request,
    background: BackgroundTasks,
    cache: ResponseCache,
    policy: CachePolicy,
    route: str,
    params: dict[str, object],
    compute: Compute,
) -> Response:
    cached = cache.get_or_compute(policy, fingerprint(route, params), compute, background.add_task)
    return to_response(request, cached, policy)
