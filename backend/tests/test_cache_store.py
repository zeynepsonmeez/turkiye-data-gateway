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


def test_gives_up_waiting_only_when_the_lock_would_have_expired(cache, clock, redis) -> None:
    key = cache._key(POLICY, "fp")
    assert redis.lock(f"{key}:lock", timeout=60).acquire(blocking=False)
    compute = Computation()
    started = clock.now

    result = cache.get_or_compute(POLICY, "fp", compute, Scheduled().append)

    assert result.status == "miss"
    assert compute.calls == 1
    assert clock.now - started >= ResponseCache.LOCK_SECONDS


def test_waits_for_a_computation_slower_than_two_seconds(clock, redis) -> None:
    # Found in a third review: waiters gave up after 2 s and all ran the query themselves.
    holder = ResponseCache(redis, clock=clock)
    key = holder._key(POLICY, "fp")
    assert redis.lock(f"{key}:lock", timeout=10).acquire(blocking=False)
    finished_at = clock.now + 5  # the holder's query takes 5 s

    def sleep(seconds: float) -> None:
        clock.advance(seconds)
        if clock.now >= finished_at and not redis.exists(key):
            holder._write(key, POLICY, b'{"from": "the slow query"}')

    compute = Computation()
    waiting = ResponseCache(redis, clock=clock, sleep=sleep)
    result = waiting.get_or_compute(POLICY, "fp", compute, Scheduled().append)

    assert (result.status, result.body) == ("hit", b'{"from": "the slow query"}')
    assert compute.calls == 0


def test_a_waiter_takes_over_when_the_holder_fails(clock, redis) -> None:
    holder = ResponseCache(redis, clock=clock)
    key = holder._key(POLICY, "fp")
    lock = redis.lock(f"{key}:lock", timeout=10)
    assert lock.acquire(blocking=False)

    def sleep(seconds: float) -> None:
        clock.advance(seconds)
        if lock.owned():
            lock.release()  # the holder's query failed: no entry, lock released

    compute = Computation()
    started = clock.now
    waiting = ResponseCache(redis, clock=clock, sleep=sleep)
    result = waiting.get_or_compute(POLICY, "fp", compute, Scheduled().append)

    assert result.status == "miss"
    assert compute.calls == 1
    assert clock.now - started < 1  # took over at once, did not wait out the lock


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


# -- entries and versions in separate instances ---------------------------------------------


def test_versions_are_kept_in_their_own_instance(clock) -> None:
    entries, versions = fakeredis.FakeRedis(), fakeredis.FakeRedis()
    cache = ResponseCache(entries, versions=versions, clock=clock)

    cache.bump("quakes")
    cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)

    assert versions.get("cache:ver:quakes") == b"1"
    assert entries.get("cache:ver:quakes") is None
    assert entries.keys("cache:quakes:1:*")


def test_a_lost_version_would_serve_old_entries_as_current(cache, redis) -> None:
    # Why versions must never be evicted: this is what happens when one is.
    old, new = Computation(), Computation()
    cache.get_or_compute(POLICY, "fp", old, Scheduled().append)  # written under version 0
    cache.bump("quakes")
    cache.get_or_compute(POLICY, "fp", new, Scheduled().append)  # version 1

    redis.delete("cache:ver:quakes")  # evicted together with the entries

    served = cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)
    assert (served.status, served.body) == ("hit", b'{"version": 1}'), "the pre-bump entry"


def test_evicting_entries_never_brings_back_an_old_one(clock) -> None:
    entries, versions = fakeredis.FakeRedis(), fakeredis.FakeRedis()
    cache = ResponseCache(entries, versions=versions, clock=clock)
    cache.get_or_compute(POLICY, "fp", Computation(), Scheduled().append)
    cache.bump("quakes")

    entries.flushall()  # allkeys-lru may drop any entry; versions are elsewhere

    fresh = Computation()
    served = cache.get_or_compute(POLICY, "fp", fresh, Scheduled().append)
    assert served.status == "miss"
    assert fresh.calls == 1
    assert versions.get("cache:ver:quakes") == b"1"
