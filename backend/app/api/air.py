from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request
from sqlalchemy import and_, cast, func, literal_column, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.params import time_window
from app.api.quakes import Geography
from app.caching.http import cached_json, get_response_cache
from app.caching.store import CachePolicy, ResponseCache
from app.db import get_session_factory
from app.models import AirReading, AirStation
from app.problems import NOT_FOUND
from app.schemas import AirReadingOut, AirReadingsOut, AirStationOut, NearAirStationOut

router = APIRouter(prefix="/v1/air", tags=["air quality"])

# A station's "latest" reading must be recent; an older one means the station is down.
LATEST_MAX_AGE = timedelta(hours=6)
DEFAULT_WINDOW = timedelta(hours=24)
MAX_RANGE = timedelta(days=31)
MAX_RADIUS_KM = 100

# Readings arrive hourly; ingestion bumps the version when new ones land.
POLICY = CachePolicy(namespace="air", fresh_seconds=300, stale_seconds=1800)

GEOM = literal_column("air_stations.geom")

Sessions = Annotated[sessionmaker[Session], Depends(get_session_factory)]
Cache = Annotated[ResponseCache, Depends(get_response_cache)]


def _latest_readings(session: Session, station_ids: list[int]) -> dict[int, AirReading]:
    """The newest reading per station from the last LATEST_MAX_AGE.

    Served by the (station_id, measured_at DESC) index.
    """
    if not station_ids:
        return {}
    cutoff = datetime.now(UTC) - LATEST_MAX_AGE
    newest = (
        select(AirReading.station_id, func.max(AirReading.measured_at).label("measured_at"))
        .where(AirReading.station_id.in_(station_ids), AirReading.measured_at >= cutoff)
        .group_by(AirReading.station_id)
        .subquery()
    )
    rows = session.scalars(
        select(AirReading).join(
            newest,
            and_(
                AirReading.station_id == newest.c.station_id,
                AirReading.measured_at == newest.c.measured_at,
            ),
        )
    )
    return {r.station_id: r for r in rows}


def _station_fields(station: AirStation, latest: AirReading | None) -> dict:
    return {
        "id": station.id,
        "name": station.name,
        "address": station.address,
        "latitude": station.latitude,
        "longitude": station.longitude,
        "latest": AirReadingOut.model_validate(latest) if latest else None,
    }


def _json_list(items: list) -> bytes:
    return ("[" + ",".join(item.model_dump_json() for item in items) + "]").encode()


@router.get("/stations", response_model=list[AirStationOut])
def stations(request: Request, background: BackgroundTasks, sessions: Sessions, cache: Cache):
    """Every station with its latest reading (null if it has not reported for 6 hours)."""

    def compute() -> bytes:
        with sessions() as session:
            rows = list(session.scalars(select(AirStation).order_by(AirStation.name)))
            latest = _latest_readings(session, [s.id for s in rows])
        return _json_list([AirStationOut(**_station_fields(s, latest.get(s.id))) for s in rows])

    return cached_json(request, background, cache, POLICY, "air.stations", {}, compute)


@router.get("/stations/near", response_model=list[NearAirStationOut])
def stations_near(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    radius_km: Annotated[float, Query(gt=0, le=MAX_RADIUS_KM)] = 10,
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
):
    """The closest stations within `radius_km`, nearest first."""

    def compute() -> bytes:
        point = cast(func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326), Geography())
        distance_m = func.ST_Distance(GEOM, point).label("distance_m")
        query = (
            select(AirStation, distance_m)
            .where(func.ST_DWithin(GEOM, point, radius_km * 1000))
            .order_by(distance_m)
            .limit(limit)
        )
        with sessions() as session:
            rows = session.execute(query).all()
            latest = _latest_readings(session, [s.id for s, _ in rows])
        items = [
            NearAirStationOut(
                **_station_fields(s, latest.get(s.id)), distance_km=round(meters / 1000, 2)
            )
            for s, meters in rows
        ]
        return _json_list(items)

    params = {"lat": lat, "lon": lon, "radius_km": radius_km, "limit": limit}
    return cached_json(request, background, cache, POLICY, "air.near", params, compute)


@router.get("/stations/{station_id}/readings", response_model=AirReadingsOut, responses=NOT_FOUND)
def readings(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    station_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    since: Annotated[datetime | None, Query(description="Default: until - 24 hours")] = None,
    until: Annotated[datetime | None, Query(description="Default: now")] = None,
):
    """Hourly readings of one station, oldest first. At most 31 days per request."""
    time_window(since, until, default=DEFAULT_WINDOW, max_range=MAX_RANGE)

    def compute() -> bytes:
        start, end = time_window(since, until, default=DEFAULT_WINDOW, max_range=MAX_RANGE)
        with sessions() as session:
            station = session.get(AirStation, station_id)
            if station is None:
                raise HTTPException(status_code=404, detail="station not found")
            rows = list(
                session.scalars(
                    select(AirReading)
                    .where(
                        AirReading.station_id == station_id,
                        AirReading.measured_at >= start,
                        AirReading.measured_at < end,
                    )
                    .order_by(AirReading.measured_at)
                )
            )
            latest = _latest_readings(session, [station_id]).get(station_id)
        body = AirReadingsOut(
            station=AirStationOut(**_station_fields(station, latest)),
            items=[AirReadingOut.model_validate(r) for r in rows],
        )
        return body.model_dump_json().encode()

    params = {"id": station_id, "since": since, "until": until}
    return cached_json(request, background, cache, POLICY, "air.readings", params, compute)
