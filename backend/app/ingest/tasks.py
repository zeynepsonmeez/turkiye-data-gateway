from redis.exceptions import LockError

from app.cache import get_redis
from app.caching.http import get_response_cache
from app.db import get_session_factory
from app.ingest.runner import run_source
from app.worker import app

LOCK_TIMEOUT_SECONDS = 300


@app.task(name="ingest.run")
def run(source: str) -> dict:
    # Beat can fire again while a slow run is still going; one run per source at a time.
    lock = get_redis().lock(f"ingest:lock:{source}", timeout=LOCK_TIMEOUT_SECONDS)
    if not lock.acquire(blocking=False):
        return {"source": source, "outcome": "skipped_locked"}
    try:
        return run_source(
            source, get_session_factory(), on_change=get_response_cache().bump
        ).as_dict()
    finally:
        try:
            lock.release()
        except LockError:
            pass  # the lock expired; nothing to release
