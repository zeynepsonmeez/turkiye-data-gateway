from celery import Celery

from app.config import get_settings

settings = get_settings()

app = Celery("gateway", broker=settings.redis_url, backend=settings.redis_url)

app.conf.update(
    timezone="Europe/Istanbul",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    # Source adapters are scheduled here in step 2, e.g.:
    # "afad-quakes": {"task": "app.ingest.tasks.run", "schedule": 60.0, "args": ["afad"]}
    beat_schedule={},
)


@app.task(name="app.worker.ping")
def ping() -> str:
    return "pong"
