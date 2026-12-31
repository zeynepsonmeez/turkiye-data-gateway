from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import air, fx, meta, quakes
from app.cache import get_redis
from app.config import get_settings
from app.db import get_engine

settings = get_settings()

app = FastAPI(
    title="Türkiye Data Gateway",
    version="0.1.0",
    docs_url="/docs",
    redoc_url=None,
)

app.include_router(quakes.router)
app.include_router(fx.router)
app.include_router(air.router)
app.include_router(meta.router)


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
