"""Circuit breaker for upstream sources.

State lives in the `source_status` row so that every worker sees it. After
FAILURE_THRESHOLD consecutive failures the circuit opens and the source is skipped. When the
open period ends, the next run is a trial: success closes the circuit, failure reopens it for
twice as long, up to MAX_OPEN.
"""

from datetime import datetime, timedelta

from app.models import SourceStatus

FAILURE_THRESHOLD = 3
BASE_OPEN = timedelta(minutes=5)
MAX_OPEN = timedelta(hours=2)
MAX_ERROR_LENGTH = 500


def is_open(status: SourceStatus, now: datetime) -> bool:
    return status.circuit_open_until is not None and now < status.circuit_open_until


def record_success(status: SourceStatus, now: datetime, record_count: int) -> None:
    status.last_success_at = now
    status.last_record_count = record_count
    status.consecutive_failures = 0
    status.circuit_open_until = None
    status.last_error = None


def record_failure(status: SourceStatus, now: datetime, error: str) -> None:
    status.consecutive_failures = (status.consecutive_failures or 0) + 1
    status.last_error = error[:MAX_ERROR_LENGTH]
    over = status.consecutive_failures - FAILURE_THRESHOLD
    if over >= 0:
        status.circuit_open_until = now + min(BASE_OPEN * 2**over, MAX_OPEN)
