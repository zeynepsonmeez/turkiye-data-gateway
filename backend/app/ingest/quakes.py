"""Normalised earthquake records and their storage, shared by all earthquake sources."""

from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.ingest.upsert import upsert_changed
from app.models import Quake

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
    """Upsert records by (source, source_event_id); return how many rows changed."""
    return upsert_changed(
        session,
        Quake,
        (asdict(r) for r in records),
        key=("source", "source_event_id"),
        constraint="uq_quakes_source_event",
        columns=UPDATABLE_COLUMNS,
    )
