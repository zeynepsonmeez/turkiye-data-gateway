from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import cast, func, literal_column, select
from sqlalchemy.orm import Session
from sqlalchemy.types import UserDefinedType

from app.api.params import MAX_LIMIT, MAX_OFFSET, next_offset, parse_bbox, time_window
from app.db import get_session
from app.models import Quake
from app.schemas import NearQuakeOut, Page, QuakeOut

router = APIRouter(prefix="/v1/quakes", tags=["quakes"])

DEFAULT_WINDOW = timedelta(days=7)
DEFAULT_NEAR_WINDOW = timedelta(days=30)
MAX_RANGE = timedelta(days=366)
MAX_RADIUS_KM = 500

SessionDep = Annotated[Session, Depends(get_session)]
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
    session: SessionDep,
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
    start, end = time_window(since, until, default=DEFAULT_WINDOW, max_range=MAX_RANGE)
    query = select(Quake).where(Quake.occurred_at >= start, Quake.occurred_at < end)

    if min_mag is not None:
        query = query.where(Quake.magnitude >= min_mag)
    if max_mag is not None:
        query = query.where(Quake.magnitude <= max_mag)
    if source is not None:
        query = query.where(Quake.source == source)
    if bbox is not None:
        box = parse_bbox(bbox)
        query = query.where(
            Quake.longitude.between(box.min_lon, box.max_lon),
            Quake.latitude.between(box.min_lat, box.max_lat),
        )

    query = query.order_by(Quake.occurred_at.desc(), Quake.id.desc()).limit(limit).offset(offset)
    items = [QuakeOut.model_validate(q) for q in session.scalars(query)]
    return Page[QuakeOut](
        items=items, limit=limit, offset=offset, next_offset=next_offset(offset, limit, len(items))
    )


@router.get("/near", response_model=Page[NearQuakeOut])
def quakes_near(
    session: SessionDep,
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

    query = query.order_by(Quake.occurred_at.desc(), Quake.id.desc()).limit(limit).offset(offset)
    items = [
        NearQuakeOut(
            **QuakeOut.model_validate(quake).model_dump(), distance_km=round(meters / 1000, 2)
        )
        for quake, meters in session.execute(query)
    ]
    return Page[NearQuakeOut](
        items=items, limit=limit, offset=offset, next_offset=next_offset(offset, limit, len(items))
    )


@router.get("/{quake_id}", response_model=QuakeOut)
def get_quake(session: SessionDep, quake_id: Annotated[int, Path(ge=1, le=2**63 - 1)]):
    quake = session.get(Quake, quake_id)
    if quake is None:
        raise HTTPException(status_code=404, detail="earthquake not found")
    return QuakeOut.model_validate(quake)
