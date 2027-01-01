"""Response cache on Redis.

Four behaviours, each there for a reason:

* Event-driven invalidation. Keys include a per-namespace version. When ingestion changes
  data it bumps the version, so every older entry stops being read at once and simply
  expires. Nothing has to be found and deleted.
* Stampede protection. On a miss, one request takes a short lock and computes; the others
  wait briefly for its result instead of all hitting the database together.
* Stale-while-revalidate. After an entry's fresh period it is still served for a while,
  and a single background refresh replaces it. Clients never wait on a refresh.
* Fail-open. If Redis is unreachable, requests are computed directly. The cache can make
  the API faster; it can never make it unavailable.

Entries and versions live in different Redis instances. Entries may be evicted under
memory pressure (allkeys-lru); versions must not be. A lost version would start again
from 0, and entries written under the old numbers would be served again as current.
"""

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from redis import Redis
from redis.exceptions import LockError, RedisError
from redis.lock import Lock

log = logging.getLogger(__name__)

CacheStatus = Literal["hit", "miss", "stale", "bypass"]
Compute = Callable[[], bytes]
Schedule = Callable[[Callable[[], None]], None]


@dataclass(frozen=True)
class CachePolicy:
    namespace: str
    fresh_seconds: int
    stale_seconds: int
    versioned: bool = True


@dataclass(frozen=True)
class CachedBody:
    body: bytes
    etag: str
    status: CacheStatus
    max_age: int


@dataclass(frozen=True)
class _Entry:
    body: bytes
    etag: str
    fresh_until: float


def etag_of(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()[:32]


class ResponseCache:
    # How long one computation may hold an entry's lock, and so how long others wait.
    LOCK_SECONDS = 10
    POLL_SECONDS = 0.05

    def __init__(
        self,
        redis: Redis,
        *,
        versions: Redis | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        enabled: bool = True,
    ) -> None:
        self.redis = redis
        # Namespace versions; the entries' instance unless a non-evicting one is given.
        self.versions = versions if versions is not None else redis
        self.clock = clock
        self.sleep = sleep
        self.enabled = enabled

    # -- versions -------------------------------------------------------------------------

    def bump(self, namespace: str) -> int:
        """Invalidate every entry in a namespace."""
        return int(self.versions.incr(f"cache:ver:{namespace}"))

    def _key(self, policy: CachePolicy, fp: str) -> str:
        version = "-"
        if policy.versioned:
            raw = self.versions.get(f"cache:ver:{policy.namespace}")
            version = raw.decode() if isinstance(raw, bytes) else str(raw or 0)
        return f"cache:{policy.namespace}:{version}:{fp}"

    # -- main entry point -----------------------------------------------------------------

    def get_or_compute(
        self, policy: CachePolicy, fp: str, compute: Compute, schedule: Schedule
    ) -> CachedBody:
        if not self.enabled:
            return self._uncached(compute)
        try:
            key = self._key(policy, fp)
            entry = self._read(key)
        except RedisError:
            log.warning("cache unavailable; serving %s uncached", policy.namespace, exc_info=True)
            return self._uncached(compute)

        now = self.clock()
        if entry and now < entry.fresh_until:
            return CachedBody(entry.body, entry.etag, "hit", int(entry.fresh_until - now))

        if entry:
            lock = self._try_lock(key)
            if lock is not None:
                schedule(lambda: self._refresh(key, policy, compute, lock))
            return CachedBody(entry.body, entry.etag, "stale", 0)

        return self._fill(key, policy, compute)

    # -- internals ------------------------------------------------------------------------

    def _fill(self, key: str, policy: CachePolicy, compute: Compute) -> CachedBody:
        # One request computes; the others wait for its entry for as long as its lock can
        # live, not for a fixed short time: a query slower than that would otherwise be
        # run by every waiter at once, the stampede this is meant to prevent. Each round
        # tries the lock again, so if the holder fails without writing, one waiter takes
        # over instead of all of them.
        deadline = self.clock() + self.LOCK_SECONDS
        while True:
            lock = self._try_lock(key)
            if lock is not None:
                try:
                    # The previous holder may have written the entry and released the
                    # lock just before we took it; use that rather than computing again.
                    try:
                        entry = self._read(key)
                    except RedisError:
                        entry = None
                    if entry:
                        now = self.clock()
                        return CachedBody(
                            entry.body, entry.etag, "hit", max(0, int(entry.fresh_until - now))
                        )
                    body = compute()
                    self._write(key, policy, body)
                    return CachedBody(body, etag_of(body), "miss", policy.fresh_seconds)
                finally:
                    self._release(lock)
            if self.clock() >= deadline:
                break
            self.sleep(self.POLL_SECONDS)
            try:
                entry = self._read(key)
            except RedisError:
                break
            if entry:
                now = self.clock()
                return CachedBody(
                    entry.body, entry.etag, "hit", max(0, int(entry.fresh_until - now))
                )

        # The holder outlived its lock, or Redis failed while waiting: compute directly.
        body = compute()
        self._write(key, policy, body)
        return CachedBody(body, etag_of(body), "miss", policy.fresh_seconds)

    def _refresh(self, key: str, policy: CachePolicy, compute: Compute, lock: Lock) -> None:
        try:
            self._write(key, policy, compute())
        except Exception:
            log.exception("background refresh of %s failed; the stale entry stays", key)
        finally:
            self._release(lock)

    def _uncached(self, compute: Compute) -> CachedBody:
        body = compute()
        return CachedBody(body, etag_of(body), "bypass", 0)

    def _read(self, key: str) -> _Entry | None:
        raw = self.redis.hgetall(key)
        if not raw:
            return None
        try:
            return _Entry(
                body=raw[b"body"],
                etag=raw[b"etag"].decode(),
                fresh_until=float(raw[b"fresh_until"]),
            )
        except (KeyError, ValueError, UnicodeDecodeError):
            return None

    def _write(self, key: str, policy: CachePolicy, body: bytes) -> None:
        try:
            pipe = self.redis.pipeline(transaction=True)
            pipe.hset(
                key,
                mapping={
                    "body": body,
                    "etag": etag_of(body),
                    "fresh_until": repr(self.clock() + policy.fresh_seconds),
                },
            )
            pipe.expire(key, policy.fresh_seconds + policy.stale_seconds)
            pipe.execute()
        except RedisError:
            log.warning("could not write cache entry %s", key, exc_info=True)

    def _try_lock(self, key: str) -> Lock | None:
        try:
            lock = self.redis.lock(f"{key}:lock", timeout=self.LOCK_SECONDS, blocking=False)
            return lock if lock.acquire(blocking=False) else None
        except RedisError:
            return None

    def _release(self, lock: Lock) -> None:
        try:
            lock.release()
        except (LockError, RedisError):
            pass  # expired or Redis gone; the lock times out on its own
