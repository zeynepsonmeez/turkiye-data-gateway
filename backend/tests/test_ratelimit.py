import fakeredis
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.auth.deps import rate_limit_subject
from app.auth.ratelimit import Decision, Limit, RateLimiter, RateLimitHeadersMiddleware

PER_MINUTE = Limit("test", 10, 60)


class Clock:
    def __init__(self, now: float = 6_000_000.0) -> None:  # an exact window boundary
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def limiter(clock: Clock) -> RateLimiter:
    return RateLimiter(fakeredis.FakeRedis(), clock=clock)


def test_allows_up_to_the_limit_then_refuses(limiter: RateLimiter) -> None:
    decisions = [limiter.hit("ip:1", PER_MINUTE) for _ in range(11)]

    assert all(d.allowed for d in decisions[:10])
    assert not decisions[10].allowed
    assert [d.remaining for d in decisions[:3]] == [9, 8, 7]
    # Not 60: one window later the ten requests still count as 10 * (1 - x/60), and one
    # more fits once 10 * (1 - x/60) + 1 <= 10, i.e. x >= 6 s into the next window.
    assert decisions[10].headers()["Retry-After"] == "66"


def test_buckets_are_independent(limiter: RateLimiter) -> None:
    for _ in range(10):
        limiter.hit("ip:1", PER_MINUTE)

    assert limiter.hit("ip:2", PER_MINUTE).allowed


def test_no_double_burst_across_a_window_boundary(limiter: RateLimiter, clock: Clock) -> None:
    # Ten requests at the very end of one minute...
    clock.now += 59
    for _ in range(10):
        limiter.hit("ip:1", PER_MINUTE)

    # ...a fixed window would allow ten more one second later. Sliding: still ~9.8 counted.
    clock.now += 2
    assert not limiter.hit("ip:1", PER_MINUTE).allowed


def test_previous_window_fades_out(limiter: RateLimiter, clock: Clock) -> None:
    for _ in range(10):
        limiter.hit("ip:1", PER_MINUTE)

    clock.now += 60 + 30  # halfway through the next window: 10 * 0.5 = 5 still counted
    results = [limiter.hit("ip:1", PER_MINUTE).allowed for _ in range(6)]

    assert results == [True, True, True, True, True, False]


def test_fails_open_when_redis_is_down(clock: Clock) -> None:
    class Down(fakeredis.FakeRedis):
        def pipeline(self, *args, **kwargs):
            raise RedisConnectionError("refused")

    decision = RateLimiter(Down(), clock=clock).hit("ip:1", PER_MINUTE)

    assert decision.allowed


def test_middleware_adds_headers_to_any_response() -> None:
    app = FastAPI()
    app.add_middleware(RateLimitHeadersMiddleware)

    @app.get("/")
    def endpoint(request: Request) -> dict:
        request.state.rate_limit = Decision(True, PER_MINUTE, 7, 42)
        return {}

    response = TestClient(app).get("/")

    assert response.headers["ratelimit-limit"] == "10"
    assert response.headers["ratelimit-remaining"] == "7"
    assert response.headers["ratelimit-reset"] == "42"
    assert response.headers["ratelimit-policy"] == "10;w=60"
    assert "retry-after" not in response.headers


def test_retry_after_is_long_enough(limiter: RateLimiter, clock: Clock) -> None:
    # Found in an external review: a client that waited Retry-After was refused again.
    for _ in range(PER_MINUTE.limit):
        limiter.hit("ip:1", PER_MINUTE)
    refused = limiter.hit("ip:1", PER_MINUTE)
    assert not refused.allowed

    # Keep hammering while refused; that must not extend the wait.
    for _ in range(50):
        limiter.hit("ip:1", PER_MINUTE)

    clock.now += int(limiter.hit("ip:1", PER_MINUTE).headers()["Retry-After"])
    assert limiter.hit("ip:1", PER_MINUTE).allowed


def test_refused_requests_do_not_count(limiter: RateLimiter, clock: Clock) -> None:
    for _ in range(PER_MINUTE.limit + 100):
        limiter.hit("ip:1", PER_MINUTE)

    # One full window later only the allowed requests remain, weighted by overlap.
    clock.now += 60
    decisions = [limiter.hit("ip:1", PER_MINUTE) for _ in range(PER_MINUTE.limit)]
    assert not all(d.allowed for d in decisions)  # still some overlap at the boundary
    clock.now += 60
    assert limiter.hit("ip:1", PER_MINUTE).allowed


@pytest.mark.parametrize(
    ("address", "subject"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),  # same /64, same subject
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),  # next /64, a different one
        ("::ffff:203.0.113.7", "203.0.113.7"),  # IPv4 seen through an IPv6 socket
        ("unknown", "unknown"),
    ],
)
def test_ip_limits_count_ipv6_per_64(address, subject) -> None:
    assert rate_limit_subject(address) == subject
