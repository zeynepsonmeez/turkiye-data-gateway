from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, text

from app.ingest import circuit
from app.ingest.adapters.afad import AfadQuakes
from app.ingest.quakes import store_quakes
from app.ingest.runner import run_source
from app.models import Quake, SourceStatus

pytestmark = pytest.mark.integration

FIXTURE = (Path(__file__).parent / "fixtures" / "afad_events.json").read_bytes()
NOW = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)


def records():
    return AfadQuakes().parse(FIXTURE).records


def mock_client(*responses: httpx.Response):
    queue = list(responses)
    return lambda: httpx.Client(transport=httpx.MockTransport(lambda _: queue.pop(0)))


def test_store_inserts_then_is_idempotent(session_factory) -> None:
    with session_factory() as session:
        assert store_quakes(session, records()) == 3
        session.commit()
        assert store_quakes(session, records()) == 0
        session.commit()
        assert session.scalar(select(func.count()).select_from(Quake)) == 3


def test_store_updates_only_revised_events(session_factory) -> None:
    with session_factory() as session:
        store_quakes(session, records())
        session.commit()

        revised = [replace(records()[0], magnitude=3.9), *records()[1:]]
        assert store_quakes(session, revised) == 1
        session.commit()

        magnitude = session.scalar(select(Quake.magnitude).where(Quake.source_event_id == "739788"))
        assert magnitude == 3.9


def test_store_tolerates_duplicates_within_a_batch(session_factory) -> None:
    with session_factory() as session:
        assert store_quakes(session, records() + records()) == 3


def test_generated_geography_column_matches_coordinates(session_factory) -> None:
    with session_factory() as session:
        store_quakes(session, records())
        session.commit()
        lon, lat = session.execute(
            text(
                "SELECT ST_X(geom::geometry), ST_Y(geom::geometry) "
                "FROM quakes WHERE source_event_id = '739760'"
            )
        ).one()
        assert (round(lon, 5), round(lat, 5)) == (36.22967, 37.89067)


def test_run_source_records_success(session_factory) -> None:
    result = run_source(
        "afad",
        session_factory,
        client_factory=mock_client(httpx.Response(200, content=FIXTURE)),
        now=NOW,
    )

    assert result.as_dict() == {"source": "afad", "outcome": "ok", "changed": 3, "rejected": 3}
    with session_factory() as session:
        status = session.get(SourceStatus, "afad")
        assert status.last_success_at == NOW
        assert status.last_record_count == 3
        assert status.consecutive_failures == 0


def test_an_unexpected_error_while_storing_counts_as_a_failure(
    session_factory, monkeypatch
) -> None:
    # Found in a third review: only fetch and parse errors were recorded, so a database
    # error while storing left source health showing the last success.
    def broken_store(self, session, records):
        session.execute(text("SELECT 1"))  # the run had started writing
        raise RuntimeError("constraint violated: secret row data")

    monkeypatch.setattr(AfadQuakes, "store", broken_store)

    result = run_source(
        "afad",
        session_factory,
        client_factory=mock_client(httpx.Response(200, content=FIXTURE)),
        now=NOW,
    )

    assert result.outcome == "failed"
    with session_factory() as session:
        status = session.get(SourceStatus, "afad")
        assert status.consecutive_failures == 1
        assert status.last_attempt_at == NOW
        assert status.last_success_at is None
        assert status.last_error == "unexpected RuntimeError"  # no message, no data


def test_run_source_opens_the_circuit_after_repeated_failures(session_factory) -> None:
    def failing_run(at: datetime):
        return run_source(
            "afad",
            session_factory,
            client_factory=mock_client(httpx.Response(404)),
            now=at,
        )

    for i in range(circuit.FAILURE_THRESHOLD):
        assert failing_run(NOW + timedelta(seconds=i)).outcome == "failed"

    assert failing_run(NOW + timedelta(minutes=1)).outcome == "circuit_open"

    with session_factory() as session:
        status = session.get(SourceStatus, "afad")
        assert status.consecutive_failures == circuit.FAILURE_THRESHOLD
        assert "HTTP 404" in status.last_error
        assert session.scalar(select(func.count()).select_from(Quake)) == 0


def test_run_source_recovers_when_the_circuit_closes(session_factory) -> None:
    for _ in range(circuit.FAILURE_THRESHOLD):
        run_source(
            "afad", session_factory, client_factory=mock_client(httpx.Response(404)), now=NOW
        )

    later = NOW + circuit.BASE_OPEN + timedelta(seconds=1)
    result = run_source(
        "afad",
        session_factory,
        client_factory=mock_client(httpx.Response(200, content=FIXTURE)),
        now=later,
    )

    assert result.outcome == "ok"
    with session_factory() as session:
        assert session.get(SourceStatus, "afad").circuit_open_until is None


def test_a_malformed_response_does_not_touch_stored_data(session_factory) -> None:
    run_source(
        "afad",
        session_factory,
        client_factory=mock_client(httpx.Response(200, content=FIXTURE)),
        now=NOW,
    )
    result = run_source(
        "afad",
        session_factory,
        client_factory=mock_client(httpx.Response(200, content=b"<html>maintenance</html>")),
        now=NOW + timedelta(minutes=1),
    )

    assert result.outcome == "failed"
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Quake)) == 3


def test_run_source_invalidates_the_cache_only_when_data_changes(session_factory) -> None:
    bumped: list[str] = []

    def run():
        return run_source(
            "afad",
            session_factory,
            client_factory=mock_client(httpx.Response(200, content=FIXTURE)),
            on_change=bumped.append,
            now=NOW,
        )

    run()
    run()

    assert bumped == ["quakes"]


def test_a_failing_invalidation_does_not_fail_the_run(session_factory) -> None:
    def broken(namespace: str) -> None:
        raise ConnectionError("redis down")

    result = run_source(
        "afad",
        session_factory,
        client_factory=mock_client(httpx.Response(200, content=FIXTURE)),
        on_change=broken,
        now=NOW,
    )

    assert result.outcome == "ok"
