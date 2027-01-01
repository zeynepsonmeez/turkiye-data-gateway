import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.ingest.adapters.ibb_air import READINGS_URL, STATIONS_URL, IbbAirQuality, IbbRaw
from app.ingest.base import ParseError
from app.ingest.http import FetchError
from app.schemas import aqi_category

FIXTURES = Path(__file__).parent / "fixtures"
STATIONS = (FIXTURES / "ibb_stations.json").read_bytes()
READINGS = (FIXTURES / "ibb_readings.json").read_bytes()
STATION_IDS = [s["Id"] for s in json.loads(STATIONS)][:3]
NOW = datetime(2026, 12, 31, 20, 39, tzinfo=UTC)


def adapter() -> IbbAirQuality:
    return IbbAirQuality(pause=0, sleep=lambda _: None)


def test_parse_keeps_valid_stations_with_coordinates() -> None:
    result = adapter().parse(IbbRaw(STATIONS, {}))

    stations = [r.station for r in result.records]
    assert [s.name for s in stations] == ["Maslak", "Esenler", "Kadıköy"]
    assert (round(stations[0].longitude, 4), round(stations[0].latitude, 4)) == (29.0245, 41.1001)
    # a malformed id and a non-point location
    assert result.rejected == 2


def test_readings_are_converted_from_istanbul_time_to_utc() -> None:
    result = adapter().parse(IbbRaw(STATIONS, {STATION_IDS[0]: READINGS}))
    readings = result.records[0].readings

    # The source stamps 21:00, 22:00 and 23:00 local time (UTC+3).
    assert [r.measured_at.hour for r in readings] == [18, 19, 20]
    assert all(r.measured_at.tzinfo == UTC for r in readings)


def test_readings_skip_placeholders_and_reject_invalid_values() -> None:
    result = adapter().parse(IbbRaw(STATIONS, {STATION_IDS[0]: READINGS}))
    latest = result.records[0].readings[-1]

    assert len(result.records[0].readings) == 3  # the empty final hour is not a reading
    assert (latest.pm10, latest.no2, latest.co, latest.aqi) == (64.5, 70.4, None, 43.0)
    assert latest.dominant_pollutant == "PM10"
    # 2 bad stations + a negative concentration + an unparseable time
    assert result.rejected == 4


def test_failed_stations_are_counted_as_rejected() -> None:
    raw = IbbRaw(STATIONS, {STATION_IDS[0]: READINGS}, failed_stations=2)
    assert adapter().parse(raw).rejected == 6


def test_unexpected_payloads_are_refused() -> None:
    with pytest.raises(ParseError):
        adapter().parse(IbbRaw(b"<html>maintenance</html>", {}))
    with pytest.raises(ParseError):
        adapter().parse(IbbRaw(b'{"stations": []}', {}))


def test_fetch_requests_whole_hours_in_local_time() -> None:
    # With minutes in the window the API answers with rows whose values are all null.
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url).startswith(STATIONS_URL):
            return httpx.Response(200, content=STATIONS)
        return httpx.Response(200, content=READINGS)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        raw = adapter().fetch(client, NOW)

    reading_requests = [r for r in seen if str(r.url).startswith(READINGS_URL)]
    assert len(reading_requests) == 3
    assert reading_requests[0].url.params["StartDate"] == "31.12.2026 17:00:00"
    assert reading_requests[0].url.params["EndDate"] == "31.12.2026 23:00:00"
    assert set(raw.readings) == set(STATION_IDS)


def test_fetch_tolerates_some_failing_stations() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(STATIONS_URL):
            return httpx.Response(200, content=STATIONS)
        if request.url.params["StationId"] == STATION_IDS[1]:
            return httpx.Response(403)
        return httpx.Response(200, content=READINGS)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        raw = adapter().fetch(client, NOW)

    assert raw.failed_stations == 1
    assert set(raw.readings) == {STATION_IDS[0], STATION_IDS[2]}


def test_fetch_fails_when_every_station_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(STATIONS_URL):
            return httpx.Response(200, content=STATIONS)
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(FetchError, match="all 3"):
            adapter().fetch(client, NOW)


@pytest.mark.parametrize(
    ("aqi", "category"),
    [
        (None, None),
        (0, "good"),
        (50, "good"),
        (50.5, "moderate"),
        (100, "moderate"),
        (150, "unhealthy_for_sensitive"),
        (200, "unhealthy"),
        (300, "very_unhealthy"),
        (301, "hazardous"),
    ],
)
def test_aqi_categories(aqi, category) -> None:
    assert aqi_category(aqi) == category


def test_a_run_where_no_station_has_values_fails() -> None:
    empty = b'[{"ReadTime": "2026-12-31T23:00:00", "Concentration": null, "AQI": null}]'
    raw = IbbRaw(STATIONS, {sid: empty for sid in STATION_IDS})

    with pytest.raises(ParseError, match="no station"):
        adapter().parse(raw)


def test_stations_without_any_readings_request_are_not_a_failure() -> None:
    # A station list fetched without readings is not an outage.
    assert len(adapter().parse(IbbRaw(STATIONS, {})).records) == 3


@pytest.mark.parametrize("stations", [b"[]", b'[{"Id": "not a station"}]'])
def test_an_empty_or_invalid_station_list_fails(stations) -> None:
    # Found in a third review: an empty list was stored as a successful run.
    with pytest.raises(ParseError, match="no valid stations"):
        adapter().parse(IbbRaw(stations, {}))
