"""Celery tasks. Tasks are idempotent and reload canonical job state from PostgreSQL."""

from celery import Task  # type: ignore[import-untyped]

from documind.workers.celery_app import celery_app
from documind.workers.ingestion import process_ingestion_job


@celery_app.task(  # type: ignore[untyped-decorator]
    name="documind.workers.tasks.ingest_document",
    bind=True,
    acks_late=True,
    soft_time_limit=540,
    time_limit=600,
)
def ingest_document(self: Task, job_id: str) -> str:
    return process_ingestion_job(str(job_id))
