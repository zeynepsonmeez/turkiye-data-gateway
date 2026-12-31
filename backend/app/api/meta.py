from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session_factory
from app.ingest import circuit
from app.ingest.base import SourceAdapter
from app.ingest.registry import ADAPTERS
from app.models import SourceStatus
from app.schemas import SourceHealth, SourceOut

router = APIRouter(prefix="/v1/meta", tags=["meta"])

# A source is stale when it has not succeeded for this many scheduled intervals.
STALE_AFTER_INTERVALS = 10


def health(adapter: SourceAdapter, status: SourceStatus | None, now: datetime) -> SourceHealth:
    if status is None or status.last_attempt_at is None:
        return "never_run"
    if circuit.is_open(status, now):
        return "circuit_open"
    if status.last_success_at is None or (
        (now - status.last_success_at).total_seconds()
        > adapter.info.interval_seconds * STALE_AFTER_INTERVALS
    ):
        return "stale"
    if status.consecutive_failures:
        return "degraded"
    return "ok"


@router.get("/sources", response_model=list[SourceOut])
def list_sources(sessions: Annotated[sessionmaker[Session], Depends(get_session_factory)]):
    """Every upstream source with its attribution and freshness.

    Error messages from upstream stay internal; clients only see a health label.
    """
    now = datetime.now(UTC)
    with sessions() as session:
        statuses = {s.source: s for s in session.scalars(select(SourceStatus))}
    result = []
    for name, adapter in ADAPTERS.items():
        status = statuses.get(name)
        info = adapter.info
        result.append(
            SourceOut(
                name=info.name,
                title=info.title,
                attribution=info.attribution,
                homepage=info.homepage,
                interval_seconds=info.interval_seconds,
                notes=info.notes,
                health=health(adapter, status, now),
                last_attempt_at=status.last_attempt_at if status else None,
                last_success_at=status.last_success_at if status else None,
                last_record_count=status.last_record_count if status else None,
            )
        )
    return result
