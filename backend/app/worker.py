from celery import Celery

from app.config import get_settings
from app.ingest.registry import ADAPTERS

settings = get_settings()

app = Celery(
    "gateway",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.ingest.tasks"],
)

app.conf.update(
    timezone="Europe/Istanbul",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,
    beat_schedule={
        f"ingest-{name}": {
            "task": "ingest.run",
            "schedule": float(adapter.info.interval_seconds),
            "args": [name],
        }
        for name, adapter in ADAPTERS.items()
    },
)


@app.task(name="app.worker.ping")
def ping() -> str:
    return "pong"
