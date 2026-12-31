from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_serializer


class QuakeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    occurred_at: datetime
    magnitude: float
    magnitude_type: str
    depth_km: float
    latitude: float
    longitude: float
    location: str
    province: str | None
    district: str | None

    @field_serializer("occurred_at")
    def _utc(self, value: datetime) -> datetime:
        return value.astimezone(UTC)


class NearQuakeOut(QuakeOut):
    distance_km: float


class Page[T](BaseModel):
    items: list[T]
    limit: int
    offset: int
    next_offset: int | None


SourceHealth = Literal["ok", "degraded", "stale", "circuit_open", "never_run"]


class SourceOut(BaseModel):
    name: str
    title: str
    attribution: str
    homepage: str
    interval_seconds: int
    notes: list[str]
    health: SourceHealth
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_record_count: int | None
