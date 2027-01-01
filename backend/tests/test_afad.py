from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.ingest.adapters.afad import URL, AfadQuakes
from app.ingest.base import ParseError

FIXTURE = (Path(__file__).parent / "fixtures" / "afad_events.json").read_bytes()


def test_parse_keeps_valid_events_and_counts_rejects() -> None:
    result = AfadQuakes().parse(FIXTURE)

    assert [r.source_event_id for r in result.records] == ["739788", "739786", "739760"]
    # non-numeric id, latitude out of range, and a non-object entry
    assert result.rejected == 3


def test_parse_reads_timestamps_as_utc() -> None:
    saimbeyli = AfadQuakes().parse(FIXTURE).records[2]

    assert saimbeyli.occurred_at == datetime(2026, 12, 31, 17, 51, 27, tzinfo=UTC)
    assert saimbeyli.source_updated_at == datetime(2026, 12, 31, 18, 2, 10, tzinfo=UTC)


def test_parse_converts_types() -> None:
    record = AfadQuakes().parse(FIXTURE).records[1]

    assert record.source == "afad"
    assert record.magnitude == 3.8
    assert record.depth_km == 6.58
    assert (record.latitude, record.longitude) == (35.70333, 22.68317)
    assert record.province == "İzmir"


@pytest.mark.parametrize("raw", [b"<html>maintenance</html>", b'{"error": "x"}', b"\xff\xfe"])
def test_parse_rejects_unexpected_payloads(raw: bytes) -> None:
    with pytest.raises(ParseError):
        AfadQuakes().parse(raw)


def test_fetch_requests_the_last_two_days_in_utc() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"[]")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        AfadQuakes().fetch(client, datetime(2026, 12, 31, 12, 0, tzinfo=UTC))

    params = seen[0].url.params
    assert str(seen[0].url).startswith(URL)
    assert params["start"] == "2026-12-29T12:00:00"
    assert params["end"] == "2026-12-31T12:05:00"
    assert params["format"] == "json"


@pytest.mark.parametrize("payload", [b"[]", b'[{"eventID": "x"}]'])
def test_a_window_without_valid_events_fails(payload) -> None:
    # Two days around Türkiye always hold events; none means the response changed.
    with pytest.raises(ParseError, match="no valid events"):
        AfadQuakes().parse(payload)
