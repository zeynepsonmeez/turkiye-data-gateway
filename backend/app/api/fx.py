from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.params import invalid
from app.caching.http import cached_json, get_response_cache
from app.caching.store import CachePolicy, ResponseCache
from app.db import get_session_factory
from app.models import FxRate
from app.problems import NOT_FOUND
from app.schemas import FxBulletinOut, FxHistoryOut, FxPointOut, FxRateOut

router = APIRouter(prefix="/v1/fx", tags=["exchange rates"])

SOURCE = "tcmb"
DEFAULT_HISTORY = timedelta(days=90)
MAX_HISTORY = timedelta(days=3660)
MAX_CODES = 30

# Bulletins change once a day; ingestion bumps the version when a new one lands.
POLICY = CachePolicy(namespace="fx", fresh_seconds=300, stale_seconds=3600)

Sessions = Annotated[sessionmaker[Session], Depends(get_session_factory)]
Cache = Annotated[ResponseCache, Depends(get_response_cache)]
Code = Annotated[str, Path(pattern=r"^[A-Za-z]{3}$", description="ISO 4217 code, e.g. USD")]


def parse_codes(value: str | None) -> tuple[str, ...] | None:
    if value is None:
        return None
    codes = sorted({c.strip().upper() for c in value.split(",") if c.strip()})
    if not codes or len(codes) > MAX_CODES:
        raise invalid(f"codes must list between 1 and {MAX_CODES} currencies")
    if not all(len(c) == 3 and c.isascii() and c.isalpha() for c in codes):
        raise invalid("codes must be three-letter ISO 4217 codes")
    return tuple(codes)


@router.get("/rates", response_model=FxBulletinOut, responses=NOT_FOUND)
def rates(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    on: Annotated[
        date | None,
        Query(alias="date", description="Latest bulletin on or before this day. Default: today"),
    ] = None,
    codes: Annotated[
        str | None, Query(max_length=200, description="Comma-separated, e.g. USD,EUR")
    ] = None,
):
    """The TCMB bulletin in effect on a day (weekends and holidays fall back to the last one)."""
    wanted = parse_codes(codes)

    def compute() -> bytes:
        day = on or datetime.now(UTC).date()
        with sessions() as session:
            bulletin_date = session.scalar(
                select(func.max(FxRate.bulletin_date)).where(
                    FxRate.source == SOURCE, FxRate.bulletin_date <= day
                )
            )
            if bulletin_date is None:
                raise HTTPException(status_code=404, detail="no bulletin on or before that date")
            query = select(FxRate).where(
                FxRate.source == SOURCE, FxRate.bulletin_date == bulletin_date
            )
            if wanted:
                query = query.where(FxRate.currency_code.in_(wanted))
            rows = list(session.scalars(query.order_by(FxRate.currency_code)))
        body = FxBulletinOut(
            source=SOURCE,
            bulletin_date=bulletin_date,
            bulletin_no=rows[0].bulletin_no if rows else None,
            rates=[FxRateOut.model_validate(r) for r in rows],
        )
        return body.model_dump_json().encode()

    params = {"date": on, "codes": wanted}
    return cached_json(request, background, cache, POLICY, "fx.rates", params, compute)


@router.get("/{code}/history", response_model=FxHistoryOut)
def history(
    request: Request,
    background: BackgroundTasks,
    sessions: Sessions,
    cache: Cache,
    code: Code,
    since: Annotated[date | None, Query(description="First day. Default: until - 90 days")] = None,
    until: Annotated[date | None, Query(description="Last day (inclusive). Default: today")] = None,
):
    """Daily rates of one currency, oldest first, ready to plot."""
    code = code.upper()
    if since and until and since > until:
        raise invalid("since must not be after until")
    if since and until and until - since > MAX_HISTORY:
        raise invalid(f"the range cannot be longer than {MAX_HISTORY.days} days")

    def compute() -> bytes:
        end = until or datetime.now(UTC).date()
        start = since or end - DEFAULT_HISTORY
        if end - start > MAX_HISTORY:
            start = end - MAX_HISTORY
        with sessions() as session:
            rows = list(
                session.scalars(
                    select(FxRate)
                    .where(
                        FxRate.source == SOURCE,
                        FxRate.currency_code == code,
                        FxRate.bulletin_date.between(start, end),
                    )
                    .order_by(FxRate.bulletin_date)
                )
            )
        body = FxHistoryOut(
            source=SOURCE,
            currency_code=code,
            unit=rows[-1].unit if rows else None,
            items=[FxPointOut.model_validate(r) for r in rows],
        )
        return body.model_dump_json().encode()

    params = {"code": code, "since": since, "until": until}
    return cached_json(request, background, cache, POLICY, "fx.history", params, compute)
