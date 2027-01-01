"""Load historical TCMB bulletins from the archive.

    docker compose exec worker python -m app.ingest.backfill tcmb --days 365

Weekends are skipped without a request; holidays answer 404 and are counted as missing.
Requests are spaced out to stay polite to the source.
"""

import argparse
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.ingest.adapters.tcmb import TcmbRates
from app.ingest.base import ParseError
from app.ingest.http import FetchError, NotFoundError, new_client

log = logging.getLogger(__name__)

MAX_DAYS = 3660


@dataclass(frozen=True)
class BackfillResult:
    fetched: int = 0
    missing: int = 0
    failed: int = 0
    changed: int = 0


def backfill_tcmb(
    session_factory: sessionmaker[Session],
    days: int,
    *,
    today: date | None = None,
    client_factory: Callable[[], httpx.Client] = new_client,
    on_change: Callable[[str], object] | None = None,
    pause: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> BackfillResult:
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_DAYS}")
    adapter = TcmbRates()
    today = today or datetime.now(UTC).date()
    fetched = missing = failed = changed = 0

    with client_factory() as client:
        for offset in range(days):
            day = today - timedelta(days=offset)
            if day.weekday() >= 5:
                continue
            try:
                parsed = adapter.parse(adapter.fetch_day(client, day))
            except NotFoundError:
                missing += 1
            except (FetchError, ParseError) as exc:
                failed += 1
                log.warning("tcmb %s: %s", day, exc)
            else:
                fetched += 1
                with session_factory() as session:
                    changed += adapter.store(session, parsed.records)
                    session.commit()
            sleep(pause)

    if changed and on_change is not None:
        on_change(adapter.info.cache_namespace)
    return BackfillResult(fetched, missing, failed, changed)


def main() -> None:
    from app.caching.http import get_response_cache
    from app.db import get_session_factory

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", choices=["tcmb"])
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # One line per request is noise here; failures are still logged by the adapter.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    result = backfill_tcmb(get_session_factory(), args.days, on_change=get_response_cache().bump)
    log.info(
        "tcmb backfill: %d bulletins, %d days without a bulletin, %d failed, %d rows changed",
        result.fetched,
        result.missing,
        result.failed,
        result.changed,
    )


if __name__ == "__main__":
    main()
