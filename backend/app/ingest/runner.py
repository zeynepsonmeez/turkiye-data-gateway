import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.ingest import circuit
from app.ingest.base import ParseError
from app.ingest.http import FetchError, new_client
from app.ingest.registry import ADAPTERS
from app.models import SourceStatus

log = logging.getLogger(__name__)

Outcome = Literal["ok", "failed", "circuit_open"]


@dataclass(frozen=True)
class RunResult:
    source: str
    outcome: Outcome
    changed: int = 0
    rejected: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


def run_source(
    name: str,
    session_factory: sessionmaker[Session],
    *,
    client_factory: Callable[[], httpx.Client] = new_client,
    on_change: Callable[[str], object] | None = None,
    now: datetime | None = None,
) -> RunResult:
    """Run one source once. `on_change(namespace)` is called after rows changed."""
    adapter = ADAPTERS[name]
    now = now or datetime.now(UTC)

    with session_factory() as session:
        status = session.get(SourceStatus, name) or SourceStatus(source=name)
        session.add(status)

        if circuit.is_open(status, now):
            log.info("skipping %s: circuit open until %s", name, status.circuit_open_until)
            return RunResult(name, "circuit_open")

        status.last_attempt_at = now
        try:
            with client_factory() as client:
                raw = adapter.fetch(client, now)
            parsed = adapter.parse(raw)
            changed = adapter.store(session, parsed.records)
        except (FetchError, ParseError) as exc:
            session.rollback()
            status = session.get(SourceStatus, name) or SourceStatus(source=name)
            session.add(status)
            status.last_attempt_at = now
            circuit.record_failure(status, now, str(exc))
            session.commit()
            log.warning("%s failed (%d in a row): %s", name, status.consecutive_failures, exc)
            return RunResult(name, "failed")

        circuit.record_success(status, now, len(parsed.records))
        session.commit()

    if changed and on_change is not None:
        try:
            on_change(adapter.info.cache_namespace)
        except Exception:
            # The data is stored; at worst cached responses live until their TTL.
            log.exception("%s: could not invalidate cache namespace", name)

    if parsed.rejected:
        log.warning("%s: rejected %d invalid records", name, parsed.rejected)
    log.info("%s: %d records, %d changed", name, len(parsed.records), changed)
    return RunResult(name, "ok", changed=changed, rejected=parsed.rejected)
