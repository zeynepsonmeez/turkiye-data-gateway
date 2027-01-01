"""İBB (Istanbul Metropolitan Municipality) air quality stations.

One request lists the stations; one request per station returns its hourly readings. Read
times and the request window are Istanbul local time without an offset (checked: at
20:39 UTC the latest reading was stamped 23:00). An hour that has not been measured yet
comes back as a placeholder with no values, which is skipped.

The window must start and end on the hour: with minutes in StartDate/EndDate the API still
returns one row per hour, but every value is null. This is undocumented; see
test_fetch_requests_whole_hours.

A run succeeds if at least one station answers; stations that fail are counted and logged,
and their readings arrive on a later run because every run re-reads the last six hours.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingest.base import ParseError, ParseResult, SourceAdapter, SourceInfo
from app.ingest.http import FetchError, fetch_bytes
from app.ingest.upsert import upsert_changed
from app.models import AirReading, AirStation

log = logging.getLogger(__name__)

BASE_URL = "https://api.ibb.gov.tr/havakalitesi/OpenDataPortalHandler"
STATIONS_URL = f"{BASE_URL}/GetAQIStations"
READINGS_URL = f"{BASE_URL}/GetAQIByStationId"
ISTANBUL = ZoneInfo("Europe/Istanbul")
WINDOW = timedelta(hours=6)
MAX_STATIONS = 200
MAX_READINGS_PER_STATION = 1000

POINT = re.compile(r"^POINT \((-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)\)$")
UUID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"

POLLUTANTS = ("pm10", "so2", "o3", "no2", "co")
STATION_COLUMNS = ("name", "address", "latitude", "longitude")
READING_COLUMNS = (*POLLUTANTS, "aqi", "dominant_pollutant")


@dataclass(frozen=True)
class IbbRaw:
    stations: bytes
    readings: dict[str, bytes]
    failed_stations: int = 0


@dataclass(frozen=True)
class StationRecord:
    source: str
    source_station_id: str
    name: str
    address: str | None
    latitude: float
    longitude: float


@dataclass(frozen=True)
class ReadingRecord:
    measured_at: datetime
    pm10: float | None
    so2: float | None
    o3: float | None
    no2: float | None
    co: float | None
    aqi: float | None
    dominant_pollutant: str | None


@dataclass(frozen=True)
class StationReadings:
    station: StationRecord
    readings: list[ReadingRecord] = field(default_factory=list)


class IbbStation(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    id: str = Field(alias="Id", pattern=UUID)
    name: str = Field(alias="Name", min_length=1, max_length=100)
    address: str | None = Field(default=None, alias="Adress", max_length=200)
    location: str = Field(alias="Location", max_length=100)

    def coordinates(self) -> tuple[float, float]:
        match = POINT.match(self.location)
        if not match:
            raise ValueError(f"not a WKT point: {self.location!r}")
        lon, lat = float(match[1]), float(match[2])
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("coordinates out of range")
        return lon, lat


Concentration = Annotated[float | None, Field(ge=0, lt=100_000)]


class IbbConcentration(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pm10: Concentration = Field(default=None, alias="PM10")
    so2: Concentration = Field(default=None, alias="SO2")
    o3: Concentration = Field(default=None, alias="O3")
    no2: Concentration = Field(default=None, alias="NO2")
    co: Concentration = Field(default=None, alias="CO")


class IbbAqi(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    index: float | None = Field(default=None, alias="AQIIndex", ge=0, le=1000)
    dominant: str | None = Field(
        default=None, alias="ContaminantParameter", pattern=r"^[A-Za-z0-9.]{1,8}$"
    )


class IbbReading(BaseModel):
    model_config = ConfigDict(extra="ignore")

    read_time: datetime = Field(alias="ReadTime")
    concentration: IbbConcentration | None = Field(default=None, alias="Concentration")
    aqi: IbbAqi | None = Field(default=None, alias="AQI")

    @field_validator("read_time")
    @classmethod
    def istanbul_to_utc(cls, value: datetime) -> datetime:
        local = value.replace(tzinfo=ISTANBUL) if value.tzinfo is None else value
        return local.astimezone(UTC)

    def is_placeholder(self) -> bool:
        return self.concentration is None and (self.aqi is None or self.aqi.index is None)


def _local(moment: datetime) -> str:
    return moment.astimezone(ISTANBUL).strftime("%d.%m.%Y %H:%M:%S")


class IbbAirQuality(SourceAdapter[StationReadings, IbbRaw]):
    info = SourceInfo(
        name="ibb_air",
        title="İBB air quality monitoring stations",
        attribution="İstanbul Büyükşehir Belediyesi (İBB) Açık Veri Portalı",
        interval_seconds=3600,
        homepage="https://data.ibb.gov.tr/",
        cache_namespace="air",
        notes=[
            "Istanbul only. Hourly readings; the AQI follows the national index bands.",
            "Concentrations in µg/m³ as published by the source.",
        ],
    )

    def __init__(self, pause: float = 0.2, sleep: Callable[[float], None] = time.sleep) -> None:
        self.pause = pause
        self.sleep = sleep

    def fetch(self, client: httpx.Client, now: datetime) -> IbbRaw:
        stations_raw = fetch_bytes(client, STATIONS_URL)
        station_ids = [s.id for s, _ in self._stations(stations_raw)[0]]
        end = now.astimezone(ISTANBUL).replace(minute=0, second=0, microsecond=0)
        params = {"StartDate": _local(end - WINDOW), "EndDate": _local(end)}

        readings: dict[str, bytes] = {}
        failed = 0
        for station_id in station_ids:
            try:
                readings[station_id] = fetch_bytes(
                    client, READINGS_URL, params={"StationId": station_id, **params}
                )
            except FetchError as exc:
                failed += 1
                log.warning("ibb_air station %s: %s", station_id, exc)
            self.sleep(self.pause)

        if station_ids and not readings:
            raise FetchError(f"all {len(station_ids)} İBB stations failed")
        return IbbRaw(stations_raw, readings, failed)

    def parse(self, raw: IbbRaw) -> ParseResult[StationReadings]:
        stations, rejected = self._stations(raw.stations)
        rejected += raw.failed_stations

        results: list[StationReadings] = []
        for station, (lon, lat) in stations:
            readings: list[ReadingRecord] = []
            payload = raw.readings.get(station.id)
            if payload is not None:
                parsed, bad = self._readings(payload)
                readings, rejected = parsed, rejected + bad
            results.append(
                StationReadings(
                    StationRecord(
                        source=self.info.name,
                        source_station_id=station.id.lower(),
                        name=station.name,
                        address=station.address or None,
                        latitude=lat,
                        longitude=lon,
                    ),
                    readings,
                )
            )
        # Stations answered but not one reading had values: the source is degraded even if
        # every request succeeded. Failing loudly keeps this visible in source health.
        if raw.readings and not any(r.readings for r in results):
            raise ParseError("İBB returned readings for no station; all values were empty")
        return ParseResult(results, rejected)

    def store(self, session: Session, records: list[StationReadings]) -> int:
        changed = upsert_changed(
            session,
            AirStation,
            (asdict(r.station) for r in records),
            key=("source", "source_station_id"),
            constraint="uq_air_stations_source_station",
            columns=STATION_COLUMNS,
        )
        ids = dict(
            session.execute(
                select(AirStation.source_station_id, AirStation.id).where(
                    AirStation.source == self.info.name,
                    AirStation.source_station_id.in_(
                        [r.station.source_station_id for r in records]
                    ),
                )
            ).all()
        )
        rows = [
            {"station_id": ids[r.station.source_station_id], **asdict(reading)}
            for r in records
            for reading in r.readings
        ]
        changed += upsert_changed(
            session,
            AirReading,
            rows,
            key=("station_id", "measured_at"),
            constraint="uq_air_readings_station_time",
            columns=READING_COLUMNS,
        )
        return changed

    # -- parsing helpers ------------------------------------------------------------------

    def _stations(self, raw: bytes) -> tuple[list[tuple[IbbStation, tuple[float, float]]], int]:
        payload = _json_array(raw, "station list")
        if len(payload) > MAX_STATIONS:
            raise ParseError(f"İBB lists more than {MAX_STATIONS} stations")
        stations, rejected = [], 0
        for item in payload:
            try:
                station = IbbStation.model_validate(item)
                stations.append((station, station.coordinates()))
            except (ValidationError, ValueError):
                rejected += 1
        # Istanbul has dozens of stations; an empty or entirely invalid list means the
        # format changed, not that the network was switched off.
        if not stations:
            raise ParseError(f"İBB listed no valid stations ({rejected} rejected)")
        return stations, rejected

    def _readings(self, raw: bytes) -> tuple[list[ReadingRecord], int]:
        try:
            payload = _json_array(raw, "readings")
        except ParseError:
            return [], 1
        readings, rejected = [], 0
        for item in payload[:MAX_READINGS_PER_STATION]:
            try:
                reading = IbbReading.model_validate(item)
            except ValidationError:
                rejected += 1
                continue
            if reading.is_placeholder():
                continue
            c, a = reading.concentration, reading.aqi
            readings.append(
                ReadingRecord(
                    measured_at=reading.read_time,
                    pm10=c.pm10 if c else None,
                    so2=c.so2 if c else None,
                    o3=c.o3 if c else None,
                    no2=c.no2 if c else None,
                    co=c.co if c else None,
                    aqi=a.index if a else None,
                    dominant_pollutant=a.dominant.upper() if a and a.dominant else None,
                )
            )
        return readings, rejected


def _json_array(raw: bytes, what: str) -> list:
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ParseError(f"İBB {what} is not valid JSON") from exc
    if not isinstance(payload, list):
        raise ParseError(f"İBB {what} is not a JSON array")
    return payload
