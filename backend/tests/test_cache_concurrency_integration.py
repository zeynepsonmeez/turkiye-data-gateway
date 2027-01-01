"""Stampede protection against a real Redis, with real threads."""

import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from redis import Redis

from app.caching.store import CachePolicy, ResponseCache

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="TEST_REDIS_URL is not set"),
]


@pytest.mark.parametrize(
    ("clients", "query_seconds"),
    [
        (50, 0.3),
        # Slower than the old 2 s wait, after which every waiter ran the query itself.
        (20, 3.0),
    ],
)
def test_concurrent_misses_compute_once(clients, query_seconds) -> None:
    redis = Redis.from_url(os.environ["TEST_REDIS_URL"])
    policy = CachePolicy(namespace=f"test-{uuid.uuid4().hex}", fresh_seconds=30, stale_seconds=30)
    calls = 0
    calls_lock = threading.Lock()
    start = threading.Barrier(clients)

    def slow_query() -> bytes:
        nonlocal calls
        with calls_lock:
            calls += 1
        time.sleep(query_seconds)
        return b'{"ok": true}'

    def request() -> str:
        start.wait()
        cache = ResponseCache(redis)
        return cache.get_or_compute(policy, "same-key", slow_query, lambda task: None).status

    with ThreadPoolExecutor(max_workers=clients) as pool:
        statuses = list(pool.map(lambda _: request(), range(clients)))

    assert calls == 1
    assert statuses.count("miss") == 1
    assert statuses.count("hit") == clients - 1
