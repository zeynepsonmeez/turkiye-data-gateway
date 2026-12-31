from datetime import UTC, datetime, timedelta

from app.ingest import circuit
from app.models import SourceStatus

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def fresh() -> SourceStatus:
    return SourceStatus(source="afad", consecutive_failures=0)


def test_stays_closed_below_the_threshold() -> None:
    status = fresh()
    for _ in range(circuit.FAILURE_THRESHOLD - 1):
        circuit.record_failure(status, NOW, "timeout")

    assert not circuit.is_open(status, NOW)


def test_opens_at_the_threshold_and_closes_after_the_open_period() -> None:
    status = fresh()
    for _ in range(circuit.FAILURE_THRESHOLD):
        circuit.record_failure(status, NOW, "timeout")

    assert circuit.is_open(status, NOW)
    assert circuit.is_open(status, NOW + circuit.BASE_OPEN - timedelta(seconds=1))
    assert not circuit.is_open(status, NOW + circuit.BASE_OPEN)


def test_open_period_doubles_on_each_failed_trial_up_to_the_maximum() -> None:
    status = fresh()
    periods = []
    for _ in range(circuit.FAILURE_THRESHOLD + 6):
        circuit.record_failure(status, NOW, "timeout")
        if status.circuit_open_until:
            periods.append(status.circuit_open_until - NOW)

    assert periods[:4] == [timedelta(minutes=m) for m in (5, 10, 20, 40)]
    assert periods[-1] == circuit.MAX_OPEN


def test_success_resets_everything() -> None:
    status = fresh()
    for _ in range(circuit.FAILURE_THRESHOLD):
        circuit.record_failure(status, NOW, "timeout")

    circuit.record_success(status, NOW, record_count=42)

    assert not circuit.is_open(status, NOW)
    assert status.consecutive_failures == 0
    assert status.last_error is None
    assert status.last_record_count == 42


def test_error_messages_are_truncated() -> None:
    status = fresh()
    circuit.record_failure(status, NOW, "x" * 10_000)

    assert len(status.last_error) == circuit.MAX_ERROR_LENGTH
