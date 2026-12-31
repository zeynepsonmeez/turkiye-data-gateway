from collections.abc import Callable

import fakeredis
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.caching.store import CachePolicy, ResponseCache

POLICY = CachePolicy(namespace="quakes", fresh_seconds=30, stale_seconds=300)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Computation:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> bytes:
        self.calls += 1
        return f'{{"version": {self.calls}}}'.encode()


class Scheduled(list[Callable[[], None]]):
    def run_all(self) -> None:
        while self:
            self.pop(0)()


@pytest.fixture
def redis():
    return fakeredis.FakeRedis()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cache(redis, clock):
    return ResponseCache(redis, clock=clock, sleep=clock.advance)


def test_miss_then_hit(cache) -> None:
    compute, scheduled = Computation(), Scheduled()

    first = cache.get_or_compute(POLICY, "fp", compute, scheduled.append)
    second = cache.get_or_compute(POLICY, "fp", compute, scheduled.append)

    assert (first.status, second.status) == ("miss", "hit")
    assert first.body == second.body
    assert first.etag == second.etag
    assert compute.calls == 1


def test_hit_reports_remaining_freshness(cache, clock) -> None:
    cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)
    clock.advance(10)

    assert cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append).max_age == 20


def test_version_bump_invalidates_the_namespace(cache) -> None:
    compute, scheduled = Computation(), Scheduled()
    cache.get_or_compute(POLICY, "fp", compute, scheduled.append)

    cache.bump("quakes")
    after = cache.get_or_compute(POLICY, "fp", compute, scheduled.append)

    assert after.status == "miss"
    assert compute.calls == 2


def test_other_namespaces_survive_a_bump(cache) -> None:
    other = CachePolicy(namespace="fx", fresh_seconds=30, stale_seconds=300)
    cache.get_or_compute(other, "fp", Computation(), Scheduled().append)

    cache.bump("quakes")

    assert cache.get_or_compute(other, "fp", Computation(), Scheduled().append).status == "hit"


def test_stale_entry_is_served_while_one_refresh_runs(cache, clock) -> None:
    compute, scheduled = Computation(), Scheduled()
    cache.get_or_compute(POLICY, "fp", compute, scheduled.append)
    clock.advance(POLICY.fresh_seconds + 1)

    a = cache.get_or_compute(POLICY, "fp", compute, scheduled.append)
    b = cache.get_or_compute(POLICY, "fp", compute, scheduled.append)

    assert (a.status, b.status) == ("stale", "stale")
    assert a.body == b'{"version": 1}'
    assert len(scheduled) == 1, "only one request may trigger the refresh"

    scheduled.run_all()
    refreshed = cache.get_or_compute(POLICY, "fp", compute, scheduled.append)
    assert refreshed.status == "hit"
    assert refreshed.body == b'{"version": 2}'


def test_failed_refresh_keeps_the_stale_entry(cache, clock) -> None:
    cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)
    clock.advance(POLICY.fresh_seconds + 1)

    def broken() -> bytes:
        raise RuntimeError("database down")

    scheduled = Scheduled()
    stale = cache.get_or_compute(POLICY, "fp", broken, scheduled.append)
    scheduled.run_all()

    again = cache.get_or_compute(POLICY, "fp", broken, Scheduled().append)
    assert stale.status == again.status == "stale"
    assert again.body == b'{"version": 1}'


def test_entry_expires_after_the_stale_period(cache, clock, redis) -> None:
    cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)

    (key,) = [k for k in redis.keys("cache:quakes:*") if not k.endswith(b":lock")]
    assert redis.ttl(key) == POLICY.fresh_seconds + POLICY.stale_seconds


def test_waits_for_a_concurrent_computation_instead_of_repeating_it(cache, clock, redis) -> None:
    compute = Computation()
    # Another request already holds the lock for this entry...
    holder = ResponseCache(redis, clock=clock)
    key = holder._key(POLICY, "fp")
    lock = redis.lock(f"{key}:lock", timeout=10)
    assert lock.acquire(blocking=False)

    # ...and finishes while we are polling.
    def sleep_then_finish(seconds: float) -> None:
        clock.advance(seconds)
        holder._write(key, POLICY, b'{"from": "other request"}')

    waiting = ResponseCache(redis, clock=clock, sleep=sleep_then_finish)
    result = waiting.get_or_compute(POLICY, "fp", compute, Scheduled().append)

    assert result.status == "hit"
    assert result.body == b'{"from": "other request"}'
    assert compute.calls == 0


def test_gives_up_waiting_and_computes(cache, clock, redis) -> None:
    key = cache._key(POLICY, "fp")
    assert redis.lock(f"{key}:lock", timeout=10).acquire(blocking=False)
    compute = Computation()

    result = cache.get_or_compute(POLICY, "fp", compute, Scheduled().append)

    assert result.status == "miss"
    assert compute.calls == 1


def test_fails_open_when_redis_is_down(clock) -> None:
    class DownRedis(fakeredis.FakeRedis):
        def get(self, *args, **kwargs):
            raise RedisConnectionError("connection refused")

    cache = ResponseCache(DownRedis(), clock=clock)
    result = cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)

    assert result.status == "bypass"
    assert result.body == b'{"version": 1}'


def test_compute_errors_propagate_and_release_the_lock(cache, redis) -> None:
    def broken() -> bytes:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        cache.get_or_compute(POLICY, "fp", broken, Scheduled().append)

    assert not [k for k in redis.keys("*") if k.endswith(b":lock")]
    assert cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append).status == "miss"


def test_a_disabled_cache_always_computes(redis, clock) -> None:
    cache = ResponseCache(redis, clock=clock, enabled=False)
    compute = Computation()

    results = [cache.get_or_compute(POLICY, "fp", compute, Scheduled().append) for _ in range(3)]

    assert [r.status for r in results] == ["bypass"] * 3
    assert compute.calls == 3
    assert redis.keys("*") == []
