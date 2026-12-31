import fakeredis
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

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
    assert decisions[10].headers()["Retry-After"] == "60"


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
