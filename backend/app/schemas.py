from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field, field_serializer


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


AqiCategory = Literal[
    "good", "moderate", "unhealthy_for_sensitive", "unhealthy", "very_unhealthy", "hazardous"
]

# Upper bounds of the national air quality index bands, which use the same breakpoints as
# the US EPA index: 0-50 good, 51-100 moderate, and so on.
AQI_BANDS: tuple[tuple[float, AqiCategory], ...] = (
    (50, "good"),
    (100, "moderate"),
    (150, "unhealthy_for_sensitive"),
    (200, "unhealthy"),
    (300, "very_unhealthy"),
)


def aqi_category(aqi: float | None) -> AqiCategory | None:
    if aqi is None:
        return None
    for upper, category in AQI_BANDS:
        if aqi <= upper:
            return category
    return "hazardous"


class AirReadingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    measured_at: datetime
    pm10: float | None
    so2: float | None
    o3: float | None
    no2: float | None
    co: float | None
    aqi: float | None
    dominant_pollutant: str | None

    @computed_field
    @property
    def category(self) -> AqiCategory | None:
        return aqi_category(self.aqi)

    @field_serializer("measured_at")
    def _utc(self, value: datetime) -> datetime:
        return value.astimezone(UTC)


class AirStationOut(BaseModel):
    id: int
    name: str
    address: str | None
    latitude: float
    longitude: float
    latest: AirReadingOut | None


class NearAirStationOut(AirStationOut):
    distance_km: float


class AirReadingsOut(BaseModel):
    station: AirStationOut
    items: list[AirReadingOut]


class Credentials(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")

    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    created_at: datetime


class SessionOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - a scheme name, not a secret
    expires_at: datetime


class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=64, pattern=r"^[\w .:-]+$")


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="Shown once. Store it now; it cannot be retrieved later.")


class UsageOut(BaseModel):
    limit: int
    remaining: int
    window_seconds: int


class MeOut(UserOut):
    active_api_keys: int
    max_api_keys: int
    limits: dict[str, int]
