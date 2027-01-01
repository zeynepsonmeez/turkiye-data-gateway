"""AFAD earthquake catalogue.

The event filter endpoint returns a JSON array. Timestamps are UTC without an offset
(checked against Kandilli, which publishes the same events in Türkiye time, UTC+3).
Offshore events carry the nearest province, so `province` is not a reliable location.
"""

import json
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.ingest.base import ParseError, ParseResult, SourceAdapter, SourceInfo
from app.ingest.http import fetch_bytes
from app.ingest.quakes import QuakeRecord, store_quakes

URL = "https://servisnet.afad.gov.tr/apigateway/deprem/apiv2/event/filter"
LOOKBACK = timedelta(days=2)
MAX_EVENTS = 20_000


class AfadEvent(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    event_id: str = Field(alias="eventID", pattern=r"^\d{1,20}$")
    date: datetime
    magnitude: float = Field(ge=-2, le=10)
    type: str = Field(min_length=1, max_length=8)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    depth: float = Field(ge=-10, le=800)
    location: str = Field(max_length=200)
    province: str | None = Field(default=None, max_length=64)
    district: str | None = Field(default=None, max_length=64)
    last_update_date: datetime | None = Field(default=None, alias="lastUpdateDate")

    @field_validator("date", "last_update_date")
    @classmethod
    def as_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def to_record(self) -> QuakeRecord:
        return QuakeRecord(
            source=AfadQuakes.info.name,
            source_event_id=self.event_id,
            occurred_at=self.date,
            magnitude=self.magnitude,
            magnitude_type=self.type,
            depth_km=self.depth,
            latitude=self.latitude,
            longitude=self.longitude,
            location=self.location,
            province=self.province or None,
            district=self.district or None,
            source_updated_at=self.last_update_date,
        )


class AfadQuakes(SourceAdapter[QuakeRecord]):
    info = SourceInfo(
        name="afad",
        title="AFAD earthquake catalogue",
        attribution="T.C. İçişleri Bakanlığı Afet ve Acil Durum Yönetimi Başkanlığı (AFAD)",
        interval_seconds=60,
        homepage="https://deprem.afad.gov.tr/",
        cache_namespace="quakes",
        notes=["Offshore events are labelled with the nearest province."],
    )

    def fetch(self, client: httpx.Client, now: datetime) -> bytes:
        # The last two days are fetched every time so that revised events are picked up.
        params = {
            "start": _fmt(now - LOOKBACK),
            "end": _fmt(now + timedelta(minutes=5)),
            "format": "json",
        }
        return fetch_bytes(client, URL, params=params)

    def parse(self, raw: bytes) -> ParseResult[QuakeRecord]:
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ParseError("AFAD response is not valid JSON") from exc
        if not isinstance(payload, list):
            raise ParseError("AFAD response is not a JSON array")
        if len(payload) > MAX_EVENTS:
            raise ParseError(f"AFAD response has more than {MAX_EVENTS} events")

        records: list[QuakeRecord] = []
        rejected = 0
        for item in payload:
            try:
                records.append(AfadEvent.model_validate(item).to_record())
            except ValidationError:
                rejected += 1
        # The window is two days of every magnitude around Türkiye, which always has dozens
        # of events. Nothing valid in it means the response changed, not a quiet two days.
        if not records:
            raise ParseError(f"AFAD returned no valid events ({rejected} rejected)")
        return ParseResult(records, rejected)

    def store(self, session: Session, records: list[QuakeRecord]) -> int:
        return store_quakes(session, records)


def _fmt(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
