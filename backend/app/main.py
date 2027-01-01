from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import docs
from app.api import air, auth, fx, me, meta, quakes
from app.auth.deps import enforce_rate_limit
from app.auth.ratelimit import RateLimitHeadersMiddleware
from app.cache import get_redis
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

app.add_middleware(RateLimitHeadersMiddleware)

# Data endpoints: anonymous (per-IP limit) or with an API key (per-key limit and quota).
data = [Depends(enforce_rate_limit)]
app.include_router(quakes.router, dependencies=data)
app.include_router(fx.router, dependencies=data)
app.include_router(air.router, dependencies=data)
app.include_router(meta.router, dependencies=data)

# Accounts: their own stricter limits and session authentication.
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(docs.router)


@app.get("/health/live", tags=["health"])
def live() -> dict[str, str]:
    """Is the process up? Does not touch dependencies."""
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready() -> JSONResponse:
    """Can we reach the database and Redis?"""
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
    return JSONResponse(status_code=200 if healthy else 503, content={"checks": checks})
