"""Normalised earthquake records and their storage, shared by all earthquake sources."""

from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Quake

BATCH_SIZE = 1000

UPDATABLE_COLUMNS = (
    "occurred_at",
    "magnitude",
    "magnitude_type",
    "depth_km",
    "latitude",
    "longitude",
    "location",
    "province",
    "district",
    "source_updated_at",
)


@dataclass(frozen=True)
class QuakeRecord:
    source: str
    source_event_id: str
    occurred_at: datetime
    magnitude: float
    magnitude_type: str
    depth_km: float
    latitude: float
    longitude: float
    location: str
    province: str | None
    district: str | None
    source_updated_at: datetime | None


def store_quakes(session: Session, records: list[QuakeRecord]) -> int:
    """Upsert records by (source, source_event_id); return how many rows changed.

    Rows whose values are identical to what is stored are left untouched, so the count is
    only the real inserts and updates. That count drives cache invalidation later.
    """
    # A source can list the same event twice; the last occurrence wins.
    unique = {(r.source, r.source_event_id): r for r in records}
    rows = [asdict(r) for r in unique.values()]

    changed = 0
    for start in range(0, len(rows), BATCH_SIZE):
        stmt = insert(Quake).values(rows[start : start + BATCH_SIZE])
        excluded = stmt.excluded
        differs = [
            getattr(Quake, column).is_distinct_from(getattr(excluded, column))
            for column in UPDATABLE_COLUMNS
        ]
        stmt = stmt.on_conflict_do_update(
            constraint="uq_quakes_source_event",
            set_={
                **{c: getattr(excluded, c) for c in UPDATABLE_COLUMNS},
                "updated_at": func.now(),
            },
            where=or_(*differs),
        ).returning(Quake.id)
        # rowcount is not reliable for multi-row upserts with psycopg 3; count RETURNING rows.
        changed += len(session.execute(stmt).all())
    return changed
