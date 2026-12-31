"""Validation shared by endpoints. Limits keep any single request cheap (OWASP API4)."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

MAX_LIMIT = 500
MAX_OFFSET = 10_000


@dataclass(frozen=True)
class BBox:
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float


def invalid(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def time_window(
    since: datetime | None,
    until: datetime | None,
    *,
    default: timedelta,
    max_range: timedelta,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Resolve an optional [since, until) window; naive datetimes are read as UTC."""
    end = as_utc(until) if until else (now or datetime.now(UTC))
    start = as_utc(since) if since else end - default
    if start >= end:
        raise invalid("since must be earlier than until")
    if end - start > max_range:
        raise invalid(f"the time range cannot be longer than {max_range.days} days")
    return start, end


def parse_bbox(value: str) -> BBox:
    parts = value.split(",")
    if len(parts) != 4:
        raise invalid("bbox must be min_lon,min_lat,max_lon,max_lat")
    try:
        min_lon, min_lat, max_lon, max_lat = (float(p) for p in parts)
    except ValueError:
        raise invalid("bbox values must be numbers") from None
    if not all(math.isfinite(v) for v in (min_lon, min_lat, max_lon, max_lat)):
        raise invalid("bbox values must be finite")
    if not (-180 <= min_lon < max_lon <= 180 and -90 <= min_lat < max_lat <= 90):
        raise invalid("bbox is out of range or its corners are in the wrong order")
    return BBox(min_lon, min_lat, max_lon, max_lat)


def next_offset(offset: int, limit: int, returned: int) -> int | None:
    if returned < limit or offset + limit > MAX_OFFSET:
        return None
    return offset + limit
