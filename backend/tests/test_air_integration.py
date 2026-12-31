from dataclasses import replace
from datetime import UTC, datetime, timedelta

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.db import get_session_factory
from app.ingest.adapters.ibb_air import (
    IbbAirQuality,
    ReadingRecord,
    StationReadings,
    StationRecord,
)
from app.main import app
from app.models import AirReading, AirStation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)


def station(sid: str, name: str, lat: float, lon: float) -> StationRecord:
    return StationRecord("ibb_air", sid, name, f"İstanbul / {name}", lat, lon)


def reading(hours_ago: int, aqi: float, pm10: float = 40.0) -> ReadingRecord:
    return ReadingRecord(
        measured_at=NOW - timedelta(hours=hours_ago),
        pm10=pm10,
        so2=3.0,
        o3=5.0,
        no2=60.0,
        co=None,
        aqi=aqi,
        dominant_pollutant="PM10",
    )


def batch() -> list[StationReadings]:
    return [
        StationReadings(
            station("a1", "Maslak", 41.1001, 29.0245), [reading(2, 30), reading(1, 42)]
        ),
        StationReadings(station("b2", "Kadıköy", 40.9910, 29.0270), [reading(1, 120, pm10=180)]),
        # Reported, but not for more than six hours: no "latest" reading.
        StationReadings(station("c3", "Silivri", 41.0730, 28.2460), [reading(10, 20)]),
    ]


@pytest.fixture
def client(session_factory):
    with session_factory() as session:
        IbbAirQuality().store(session, batch())
        session.commit()
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_response_cache] = lambda: ResponseCache(fakeredis.FakeRedis())
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_store_is_idempotent_and_updates_revised_readings(session_factory) -> None:
    adapter = IbbAirQuality()
    with session_factory() as session:
        assert adapter.store(session, batch()) == 3 + 4
        assert adapter.store(session, batch()) == 0

        revised = batch()
        revised[0] = replace(revised[0], readings=[reading(2, 30), reading(1, 55)])
        assert adapter.store(session, revised) == 1
        session.commit()

        assert session.scalar(select(func.count()).select_from(AirStation)) == 3
        assert session.scalar(select(func.count()).select_from(AirReading)) == 4


def test_stations_include_the_latest_recent_reading(client: TestClient) -> None:
    stations = {s["name"]: s for s in client.get("/v1/air/stations").json()}

    assert stations["Maslak"]["latest"]["aqi"] == 42
    assert stations["Maslak"]["latest"]["category"] == "good"
    assert stations["Kadıköy"]["latest"]["category"] == "unhealthy_for_sensitive"
    assert stations["Silivri"]["latest"] is None


def test_near_orders_by_distance(client: TestClient) -> None:
    # Levent, between Maslak (~4 km) and Kadıköy (~10 km); Silivri is ~65 km away.
    body = client.get("/v1/air/stations/near?lat=41.08&lon=29.01&radius_km=20").json()

    assert [s["name"] for s in body] == ["Maslak", "Kadıköy"]
    assert body[0]["distance_km"] < body[1]["distance_km"] < 20


def test_readings_are_oldest_first(client: TestClient) -> None:
    maslak = next(s for s in client.get("/v1/air/stations").json() if s["name"] == "Maslak")

    body = client.get(f"/v1/air/stations/{maslak['id']}/readings").json()

    assert body["station"]["name"] == "Maslak"
    assert [r["aqi"] for r in body["items"]] == [30, 42]
    assert body["items"][0]["measured_at"].endswith("Z")


def test_unknown_station_is_404(client: TestClient) -> None:
    assert client.get("/v1/air/stations/999999/readings").status_code == 404


@pytest.mark.parametrize(
    "query",
    [
        "/v1/air/stations/near?lat=41&lon=29&radius_km=101",
        "/v1/air/stations/near?lat=41&lon=29&limit=51",
        "/v1/air/stations/near?lat=41",
        "/v1/air/stations/1/readings?since=2026-01-01T00:00:00Z&until=2026-03-01T00:00:00Z",
        "/v1/air/stations/0/readings",
    ],
)
def test_invalid_requests_are_rejected(client: TestClient, query: str) -> None:
    assert client.get(query).status_code == 422
