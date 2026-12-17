"""Transactional outbox dispatcher: publishes job UUIDs to Redis via Celery."""

import logging
import signal
import time
from collections.abc import Callable
from typing import Any

import psycopg

from documind.settings import Settings, get_settings
from documind.workers.celery_app import celery_app

logger = logging.getLogger("documind.dispatcher")
TASK_NAME = "documind.workers.tasks.ingest_document"


def _database_url(settings: Settings) -> str:
    url = settings.dispatcher_database_url.get_secret_value()
    if not url:
        raise RuntimeError("DISPATCHER_DATABASE_URL is not configured")
    return url


def _publish_job(job_id: str) -> None:
    celery_app.send_task(TASK_NAME, args=[job_id], queue="documind")


def dispatch_once(
    settings: Settings | None = None,
    *,
    publish: Callable[[str], None] | None = None,
) -> int:
    settings = settings or get_settings()
    publish_fn = publish or _publish_job
    published_count = 0

    with psycopg.connect(_database_url(settings), autocommit=True) as conn:
        conn.execute("set role documind_dispatcher")
        rows = conn.execute(
            "select event_id, job_id, attempts from private.claim_outbox_events(%s, %s, %s)",
            (
                settings.outbox_batch_size,
                settings.outbox_lease_seconds,
                settings.outbox_max_attempts,
            ),
        ).fetchall()

        for event_id, job_id, attempts in rows:
            try:
                publish_fn(str(job_id))
            except Exception:
                backoff = min(
                    300,
                    settings.outbox_backoff_base_seconds * (2 ** max(int(attempts) - 1, 0)),
                )
                conn.execute(
                    "select private.mark_outbox_failed(%s, %s)",
                    (event_id, backoff),
                )
                logger.warning(
                    "outbox_publish_failed event_id=%s attempts=%s",
                    event_id,
                    attempts,
                )
            else:
                conn.execute(
                    "select private.mark_outbox_published(%s)",
                    (event_id,),
                )
                published_count += 1
    return published_count


def run_dispatcher() -> None:
    settings = get_settings()
    stopping = False

    def handle_stop(signum: int, frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)
    logger.info("dispatcher_started")
    while not stopping:
        try:
            count = dispatch_once(settings)
            if count:
                logger.info("dispatcher_published count=%s", count)
        except Exception as exc:
            logger.error("dispatcher_error error_type=%s", type(exc).__name__)
        time.sleep(settings.dispatcher_poll_seconds)
    logger.info("dispatcher_stopped")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_dispatcher()
