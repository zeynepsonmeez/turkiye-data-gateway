from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.params import next_offset, parse_bbox, time_window
from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.db import get_session_factory
from app.main import app

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def test_time_window_defaults_and_reads_naive_as_utc() -> None:
    start, end = time_window(
        None, None, default=timedelta(days=7), max_range=timedelta(days=30), now=NOW
    )
    assert (start, end) == (NOW - timedelta(days=7), NOW)

    start, _ = time_window(
        datetime(2026, 12, 30), NOW, default=timedelta(days=7), max_range=timedelta(days=30)
    )
    assert start == datetime(2026, 12, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("since", "until"),
    [(NOW, NOW), (NOW, NOW - timedelta(hours=1)), (NOW - timedelta(days=31), NOW)],
)
def test_time_window_rejects_empty_reversed_or_too_long(since, until) -> None:
    with pytest.raises(HTTPException) as exc:
        time_window(since, until, default=timedelta(days=7), max_range=timedelta(days=30))
    assert exc.value.status_code == 422


def test_parse_bbox_accepts_turkiye() -> None:
    box = parse_bbox("25.5,35.8,44.8,42.1")
    assert (box.min_lon, box.max_lat) == (25.5, 42.1)


@pytest.mark.parametrize(
    "value",
    ["1,2,3", "a,b,c,d", "nan,1,2,3", "30,40,20,45", "-200,0,10,10", "0,0,10,10,5", "inf,0,1,1"],
)
def test_parse_bbox_rejects_bad_input(value: str) -> None:
    with pytest.raises(HTTPException):
        parse_bbox(value)


def test_next_offset_stops_at_the_last_page_and_the_offset_cap() -> None:
    assert next_offset(0, 100, 100) == 100
    assert next_offset(0, 100, 42) is None
    assert next_offset(9_950, 100, 100) is None


@pytest.fixture
def client():
    # Validation fails before the cache or the database is touched.
    app.dependency_overrides[get_session_factory] = lambda: None
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "query",
    [
        "/v1/quakes?limit=501",
        "/v1/quakes?limit=0",
        "/v1/quakes?offset=10001",
        "/v1/quakes?min_mag=11",
        "/v1/quakes?bbox=1,2,3",
        "/v1/quakes?source=kandilli",
        "/v1/quakes?since=2020-01-01T00:00:00&until=2026-01-01T00:00:00",
        "/v1/quakes?since=not-a-date",
        "/v1/quakes/near?lat=39&lon=35&radius_km=501",
        "/v1/quakes/near?lat=91&lon=35",
        "/v1/quakes/near?lon=35",
        "/v1/quakes/0",
        "/v1/quakes/abc",
    ],
)
def test_invalid_requests_are_rejected_with_422(client: TestClient, query: str) -> None:
    assert client.get(query).status_code == 422
