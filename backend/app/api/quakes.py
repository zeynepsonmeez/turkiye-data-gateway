from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request
from sqlalchemy import cast, func, literal_column, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.types import UserDefinedType

from app.api.params import MAX_LIMIT, MAX_OFFSET, BBox, next_offset, parse_bbox, time_window
from app.caching.http import cached_json, get_response_cache
from app.caching.store import CachePolicy, ResponseCache
from app.db import get_session_factory
from app.models import Quake
from app.problems import NOT_FOUND
from app.schemas import NearQuakeOut, Page, QuakeOut

router = APIRouter(prefix="/v1/quakes", tags=["quakes"])

DEFAULT_WINDOW = timedelta(days=7)
DEFAULT_NEAR_WINDOW = timedelta(days=30)
MAX_RANGE = timedelta(days=366)
MAX_RADIUS_KM = 500

# Ingestion bumps the "quakes" version whenever rows change, so a new earthquake is visible
# on the next request. The fresh period only bounds how far a default "until now" window
# can drift; after it, entries are served stale while one request refreshes them.
POLICY = CachePolicy(namespace="quakes", fresh_seconds=30, stale_seconds=300)

Sessions = Annotated[sessionmaker[Session], Depends(get_session_factory)]
Cache = Annotated[ResponseCache, Depends(get_response_cache)]
Since = Annotated[
    datetime | None, Query(description="Start (inclusive), ISO 8601. Default: see endpoint")
]
Until = Annotated[datetime | None, Query(description="End (exclusive), ISO 8601. Default: now")]
MinMag = Annotated[float | None, Query(ge=-2, le=10)]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Offset = Annotated[int, Query(ge=0, le=MAX_OFFSET)]
Source = Annotated[Literal["afad"] | None, Query()]


class Geography(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw) -> str:
        return "geography"


GEOM = literal_column("quakes.geom")


@router.get("", response_model=Page[QuakeOut])
def list_quakes(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    since: Since = None,
    until: Until = None,
    min_mag: MinMag = None,
    max_mag: Annotated[float | None, Query(ge=-2, le=10)] = None,
    bbox: Annotated[
        str | None, Query(max_length=100, description="min_lon,min_lat,max_lon,max_lat")
    ] = None,
    source: Source = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    """Earthquakes in a time window, newest first."""
    # Validate up front so a bad request is rejected before the cache is consulted.
    time_window(since, until, default=DEFAULT_WINDOW, max_range=MAX_RANGE)
    box: BBox | None = parse_bbox(bbox) if bbox is not None else None

    def compute() -> bytes:
        start, end = time_window(since, until, default=DEFAULT_WINDOW, max_range=MAX_RANGE)
        query = select(Quake).where(Quake.occurred_at >= start, Quake.occurred_at < end)
        if min_mag is not None:
            query = query.where(Quake.magnitude >= min_mag)
        if max_mag is not None:
            query = query.where(Quake.magnitude <= max_mag)
        if source is not None:
            query = query.where(Quake.source == source)
        if box is not None:
            query = query.where(
                Quake.longitude.between(box.min_lon, box.max_lon),
                Quake.latitude.between(box.min_lat, box.max_lat),
            )
        query = (
            query.order_by(Quake.occurred_at.desc(), Quake.id.desc()).limit(limit).offset(offset)
        )
        with sessions() as session:
            items = [QuakeOut.model_validate(q) for q in session.scalars(query)]
        page = Page[QuakeOut](
            items=items,
            limit=limit,
            offset=offset,
            next_offset=next_offset(offset, limit, len(items)),
        )
        return page.model_dump_json().encode()

    params = {
        "since": since,
        "until": until,
        "min_mag": min_mag,
        "max_mag": max_mag,
        "bbox": box,
        "source": source,
        "limit": limit,
        "offset": offset,
    }
    return cached_json(request, background, cache, POLICY, "quakes.list", params, compute)


@router.get("/near", response_model=Page[NearQuakeOut])
def quakes_near(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    radius_km: Annotated[float, Query(gt=0, le=MAX_RADIUS_KM)] = 100,
    since: Since = None,
    until: Until = None,
    min_mag: MinMag = None,
    limit: Limit = 100,
    offset: Offset = 0,
):
    """Earthquakes within `radius_km` of a point, newest first. Default window: 30 days."""
    time_window(since, until, default=DEFAULT_NEAR_WINDOW, max_range=MAX_RANGE)

    def compute() -> bytes:
        start, end = time_window(since, until, default=DEFAULT_NEAR_WINDOW, max_range=MAX_RANGE)
        point = cast(func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326), Geography())
        distance_m = func.ST_Distance(GEOM, point).label("distance_m")
        query = select(Quake, distance_m).where(
            Quake.occurred_at >= start,
            Quake.occurred_at < end,
            func.ST_DWithin(GEOM, point, radius_km * 1000),
        )
        if min_mag is not None:
            query = query.where(Quake.magnitude >= min_mag)
        query = (
            query.order_by(Quake.occurred_at.desc(), Quake.id.desc()).limit(limit).offset(offset)
        )
        with sessions() as session:
            items = [
                NearQuakeOut(
                    **QuakeOut.model_validate(quake).model_dump(),
                    distance_km=round(meters / 1000, 2),
                )
                for quake, meters in session.execute(query)
            ]
        page = Page[NearQuakeOut](
            items=items,
            limit=limit,
            offset=offset,
            next_offset=next_offset(offset, limit, len(items)),
        )
        return page.model_dump_json().encode()

    params = {
        "lat": lat,
        "lon": lon,
        "radius_km": radius_km,
        "since": since,
        "until": until,
        "min_mag": min_mag,
        "limit": limit,
        "offset": offset,
    }
    return cached_json(request, background, cache, POLICY, "quakes.near", params, compute)


@router.get("/{quake_id}", response_model=QuakeOut, responses=NOT_FOUND)
def get_quake(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    quake_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
):
    def compute() -> bytes:
        with sessions() as session:
            quake = session.get(Quake, quake_id)
            if quake is None:
                # Raised inside compute, so a 404 is never cached.
                raise HTTPException(status_code=404, detail="earthquake not found")
            return QuakeOut.model_validate(quake).model_dump_json().encode()

    params = {"id": quake_id}
    return cached_json(request, background, cache, POLICY, "quakes.get", params, compute)
