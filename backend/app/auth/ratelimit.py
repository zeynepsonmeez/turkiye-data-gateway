"""Sliding-window rate limiting on Redis.

A fixed window lets a client send twice the limit across a boundary (the end of one
minute and the start of the next). The sliding window counter weights the previous
window by how much of it still overlaps the last `window` seconds:

    estimate = previous_count * (1 - elapsed / window) + current_count

Two Redis keys per client and limit; INCR is atomic, so concurrent requests are counted
exactly. If Redis is unavailable the limiter fails open: nginx still enforces a coarse
per-IP limit in front of the API.
"""

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from redis import Redis
from redis.exceptions import RedisError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limit:
    name: str
    limit: int
    window_seconds: int


@dataclass(frozen=True)
class Decision:
    allowed: bool
    limit: Limit
    remaining: int
    reset_seconds: int

    def headers(self) -> dict[str, str]:
        # IETF draft-ietf-httpapi-ratelimit-headers field names.
        headers = {
            "RateLimit-Limit": str(self.limit.limit),
            "RateLimit-Remaining": str(self.remaining),
            "RateLimit-Reset": str(self.reset_seconds),
            "RateLimit-Policy": f"{self.limit.limit};w={self.limit.window_seconds}",
        }
        if not self.allowed:
            headers["Retry-After"] = str(self.reset_seconds)
        return headers


class RateLimiter:
    def __init__(self, redis: Redis, *, clock: Callable[[], float] = time.time) -> None:
        self.redis = redis
        self.clock = clock

    def hit(self, bucket: str, limit: Limit) -> Decision:
        now = self.clock()
        window = limit.window_seconds
        current = int(now // window)
        elapsed = now - current * window
        key = f"rl:{limit.name}:{bucket}"
        try:
            pipe = self.redis.pipeline(transaction=False)
            pipe.incr(f"{key}:{current}")
            pipe.expire(f"{key}:{current}", window * 2)
            pipe.get(f"{key}:{current - 1}")
            count, _, previous = pipe.execute()
        except RedisError:
            log.warning("rate limiter unavailable; allowing %s", bucket, exc_info=True)
            return Decision(True, limit, limit.limit, window)

        previous, count = int(previous or 0), int(count)
        estimate = previous * (1 - elapsed / window) + count
        if estimate <= limit.limit:
            remaining = max(0, math.floor(limit.limit - estimate))
            # When the oldest counted requests leave the window.
            return Decision(True, limit, remaining, max(1, math.ceil(window - elapsed)))

        # Refused requests are not counted: a client that keeps retrying while limited
        # must not push its own wait further out.
        self.release(bucket, limit)
        wait = retry_after(previous, count - 1, elapsed, window, limit.limit)
        return Decision(False, limit, 0, wait)

    def release(self, bucket: str, limit: Limit) -> None:
        """Take back one request counted in the current window."""
        current = int(self.clock() // limit.window_seconds)
        try:
            self.redis.decr(f"rl:{limit.name}:{bucket}:{current}")
        except RedisError:
            pass


def retry_after(previous: int, current: int, elapsed: float, window: int, limit: int) -> int:
    """Seconds until one more request fits, given the counts already in the window.

    The next request is allowed once previous * (1 - x / window) + current + 1 <= limit,
    where x is the time into the window. Solve for x in this window, or, if the current
    window alone is full, in the next one, where today's count becomes the previous one.
    """
    room = limit - current - 1
    if room >= 0:
        if previous == 0:
            return 1
        x = window * (1 - room / previous)
        if x <= window:
            return max(1, math.ceil(x - elapsed))
    # Wait for the next window; there `current` is the previous window's count.
    x_next = window * (1 - (limit - 1) / current) if current else 0
    return max(1, math.ceil(window - elapsed + x_next))


def most_restrictive(decisions: list[Decision]) -> Decision:
    """The decision to report: a refusal first, otherwise the one with least headroom."""
    refused = [d for d in decisions if not d.allowed]
    if refused:
        return max(refused, key=lambda d: d.reset_seconds)
    return min(decisions, key=lambda d: d.remaining)


class RateLimitHeadersMiddleware:
    """Copies the rate limit decision of a request onto its response.

    The limit is checked in a dependency (which can use FastAPI's dependency injection);
    this middleware adds the headers to every response, including ones that endpoints
    build themselves.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                decision: Decision | None = scope.get("state", {}).get("rate_limit")
                if decision is not None:
                    existing = {k.lower() for k, _ in message.get("headers", [])}
                    extra = [
                        (k.lower().encode(), v.encode())
                        for k, v in decision.headers().items()
                        if k.lower().encode() not in existing
                    ]
                    message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, send_with_headers)
