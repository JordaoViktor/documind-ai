"""Celery application configuration."""

from celery import Celery  # type: ignore[import-untyped]

from documind.settings import get_settings

settings = get_settings()

celery_app = Celery(
    "documind",
    broker=settings.redis_url,
    include=["documind.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_default_queue="documind",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    enable_utc=True,
    broker_transport_options={"visibility_timeout": 3600},
)
