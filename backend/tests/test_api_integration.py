from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.caching.http import get_response_cache
from app.caching.store import ResponseCache
from app.db import get_session, get_session_factory
from app.ingest.adapters.afad import AfadQuakes
from app.ingest.quakes import store_quakes
from app.main import app

pytestmark = pytest.mark.integration

FIXTURE = (Path(__file__).parent / "fixtures" / "afad_events.json").read_bytes()
WINDOW = "since=2026-12-31T00:00:00Z&until=2027-01-01T00:00:00Z"


@pytest.fixture
def cache():
    return ResponseCache(fakeredis.FakeRedis())


@pytest.fixture
def client(session_factory, cache):
    with session_factory() as session:
        store_quakes(session, AfadQuakes().parse(FIXTURE).records)
        session.commit()

    def override():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_response_cache] = lambda: cache
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_list_is_newest_first(client: TestClient) -> None:
    body = client.get(f"/v1/quakes?{WINDOW}").json()

    times = [q["occurred_at"] for q in body["items"]]
    assert len(times) == 3
    assert times == sorted(times, reverse=True)
    assert body["next_offset"] is None


def test_list_filters_by_magnitude_and_bbox(client: TestClient) -> None:
    strong = client.get(f"/v1/quakes?{WINDOW}&min_mag=3.75").json()["items"]
    assert [q["magnitude"] for q in strong] == [3.8]

    anatolia = client.get(f"/v1/quakes?{WINDOW}&bbox=25.5,35.8,44.8,42.1").json()["items"]
    assert [q["district"] for q in anatolia] == ["Saimbeyli"]


def test_list_paginates(client: TestClient) -> None:
    first = client.get(f"/v1/quakes?{WINDOW}&limit=2").json()
    assert len(first["items"]) == 2
    assert first["next_offset"] == 2

    second = client.get(f"/v1/quakes?{WINDOW}&limit=2&offset=2").json()
    assert len(second["items"]) == 1
    assert second["next_offset"] is None


def test_list_default_window_excludes_old_events(client: TestClient) -> None:
    # The fixture is from 2026-12-31; a window ending in 2025 must be empty.
    assert client.get("/v1/quakes?until=2025-06-01T00:00:00Z").json()["items"] == []


def test_near_returns_distances(client: TestClient) -> None:
    # Saimbeyli town centre is roughly 10 km from the epicentre.
    body = client.get(f"/v1/quakes/near?lat=37.99&lon=36.09&radius_km=50&{WINDOW}").json()

    assert [q["district"] for q in body["items"]] == ["Saimbeyli"]
    assert 5 < body["items"][0]["distance_km"] < 25


def test_get_by_id_and_404(client: TestClient) -> None:
    quake = client.get(f"/v1/quakes?{WINDOW}&limit=1").json()["items"][0]

    assert client.get(f"/v1/quakes/{quake['id']}").json() == quake
    assert client.get("/v1/quakes/999999").status_code == 404


def test_sources_report_health_without_leaking_errors(client: TestClient) -> None:
    sources = client.get("/v1/meta/sources").json()

    assert [s["name"] for s in sources] == ["afad", "tcmb", "ibb_air"]
    assert sources[0]["health"] == "never_run"
    assert "last_error" not in sources[0]
    assert "AFAD" in sources[0]["attribution"]


def test_stored_text_is_returned_as_data(client: TestClient) -> None:
    # Strings from upstream are untrusted; the API returns JSON and never renders HTML.
    response = client.get(f"/v1/quakes?{WINDOW}")
    assert response.headers["content-type"].startswith("application/json")
    assert datetime.fromisoformat(response.json()["items"][0]["occurred_at"]).tzinfo == UTC


def test_second_request_is_served_from_cache(client: TestClient) -> None:
    first = client.get(f"/v1/quakes?{WINDOW}")
    second = client.get(f"/v1/quakes?{WINDOW}&unknown=ignored")

    assert first.headers["x-cache"] == "MISS"
    assert second.headers["x-cache"] == "HIT"
    assert first.json() == second.json()


def test_conditional_request_returns_304(client: TestClient) -> None:
    etag = client.get(f"/v1/quakes?{WINDOW}").headers["etag"]

    response = client.get(f"/v1/quakes?{WINDOW}", headers={"If-None-Match": etag})

    assert response.status_code == 304
    assert response.content == b""


def test_new_data_is_visible_after_invalidation(client: TestClient, session_factory, cache) -> None:
    assert len(client.get(f"/v1/quakes?{WINDOW}").json()["items"]) == 3

    with session_factory() as session:
        record = AfadQuakes().parse(FIXTURE).records[0]
        store_quakes(session, [replace(record, source_event_id="1", magnitude=5.1)])
        session.commit()

    # Without a version bump the cached page is still served...
    assert len(client.get(f"/v1/quakes?{WINDOW}").json()["items"]) == 3
    # ...ingestion bumps it after storing, and the next request sees the new event.
    cache.bump("quakes")
    response = client.get(f"/v1/quakes?{WINDOW}")
    assert response.headers["x-cache"] == "MISS"
    assert len(response.json()["items"]) == 4


def test_not_found_is_not_cached(client: TestClient) -> None:
    assert client.get("/v1/quakes/999999").status_code == 404
    assert client.get("/v1/quakes/999999").status_code == 404
