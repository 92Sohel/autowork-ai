"""Optional Celery + Redis configuration for multi-worker always-on cloud deployments."""
from __future__ import annotations

import asyncio

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "autowork_ai",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "periodic-discovery": {
            "task": "autowork.run_discovery",
            "schedule": settings.DEFAULT_DISCOVERY_INTERVAL_HOURS * 3600,
        },
        "drain-queue": {
            "task": "autowork.drain_queue",
            "schedule": 30.0,
        },
    },
)


@celery_app.task(name="autowork.run_discovery", bind=True, max_retries=3, default_retry_delay=60)
def run_discovery_celery_task(self, platform_slugs=None, query="", limit=15):
    from app.core.database import SessionLocal
    from app.services.discovery.service import run_discovery_cycle

    db = SessionLocal()
    try:
        return asyncio.run(run_discovery_cycle(db, platform_slugs=platform_slugs, query=query, limit_per_platform=limit))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60 * (2 ** self.request.retries))
    finally:
        db.close()


@celery_app.task(name="autowork.drain_queue")
def drain_queue_celery_task():
    from app.services.scheduler import process_due_tasks
    return asyncio.run(process_due_tasks())
