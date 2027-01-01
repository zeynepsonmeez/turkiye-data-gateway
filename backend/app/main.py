from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import docs, problems
from app.api import air, auth, fx, me, meta, quakes
from app.auth.deps import enforce_account_rate_limit, enforce_rate_limit
from app.auth.ratelimit import RateLimitHeadersMiddleware
from app.cache import get_cache_redis, get_redis
from app.config import get_settings
from app.db import get_engine

settings = get_settings()

app = FastAPI(
    title="Türkiye Data Gateway",
    version="0.2.0",
    # /docs is served by app/docs.py with Subresource Integrity and a strict CSP.
    docs_url=None,
    redoc_url=None,
)

problems.install(app)
app.add_middleware(RateLimitHeadersMiddleware)

# Data endpoints: anonymous (per-IP limit) or with an API key (per-key limit and quota).
data = [Depends(enforce_rate_limit)]
data_errors = {**problems.INVALID, **problems.UNAUTHORIZED, **problems.RATE_LIMITED}
app.include_router(quakes.router, dependencies=data, responses=data_errors)
app.include_router(fx.router, dependencies=data, responses=data_errors)
app.include_router(air.router, dependencies=data, responses=data_errors)
app.include_router(meta.router, dependencies=data, responses=data_errors)

# Accounts: their own stricter limits and session authentication.
app.include_router(auth.router, responses={**problems.INVALID, **problems.RATE_LIMITED})
app.include_router(
    me.router,
    dependencies=[Depends(enforce_account_rate_limit)],
    responses={**problems.INVALID, **problems.UNAUTHORIZED, **problems.RATE_LIMITED},
)
app.include_router(docs.router)


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    """Is the process up? Does not touch dependencies."""
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready() -> JSONResponse:
    """Can we reach the database and Redis?

    The response cache is reported but does not decide readiness: without it the API
    still answers, from the database (fail-open).
    """
    checks: dict[str, str] = {}

    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:  # details are not leaked to the client
        checks["database"] = "unavailable"

    try:
        get_redis().ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "unavailable"

    healthy = all(v == "ok" for v in checks.values())

    try:
        get_cache_redis().ping()
        checks["cache"] = "ok"
    except Exception:
        checks["cache"] = "unavailable"

    return JSONResponse(status_code=200 if healthy else 503, content={"checks": checks})
