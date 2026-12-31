from datetime import UTC, date, datetime
from decimal import Decimal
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


class FxRateOut(BaseModel):
    """Rates are decimal strings (TRY per `unit`), so no precision is lost to floats."""

    model_config = ConfigDict(from_attributes=True)

    currency_code: str
    name_tr: str
    name_en: str
    unit: int
    forex_buying: Decimal | None
    forex_selling: Decimal | None
    banknote_buying: Decimal | None
    banknote_selling: Decimal | None


class FxBulletinOut(BaseModel):
    source: str
    bulletin_date: date
    bulletin_no: str | None
    rates: list[FxRateOut]


class FxPointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    bulletin_date: date
    forex_buying: Decimal | None
    forex_selling: Decimal | None
    banknote_buying: Decimal | None
    banknote_selling: Decimal | None


class FxHistoryOut(BaseModel):
    source: str
    currency_code: str
    unit: int | None
    items: list[FxPointOut]
