"""Reconciles stale worker leases so durable state never gets stuck."""

import argparse
import logging
import signal
import time
from typing import Any

import psycopg

from documind.infrastructure.logging import configure_logging
from documind.settings import Settings, get_settings

logger = logging.getLogger("documind.reconciler")


def _database_url(settings: Settings) -> str:
    url = settings.dispatcher_database_url.get_secret_value()
    if not url:
        raise RuntimeError("DISPATCHER_DATABASE_URL is not configured")
    return url


def reconcile_once(settings: Settings | None = None) -> dict[str, int]:
    settings = settings or get_settings()
    with psycopg.connect(_database_url(settings), autocommit=True) as conn:
        conn.execute("set role documind_dispatcher")
        row = conn.execute(
            "select private.reconcile_stale_leases(%s) as result",
            (settings.reconcile_batch_size,),
        ).fetchone()
    result: Any = row[0] if row else {}
    counts = {
        "jobs_retried": int(result.get("jobs_retried", 0)),
        "jobs_failed": int(result.get("jobs_failed", 0)),
        "jobs_cancelled": int(result.get("jobs_cancelled", 0)),
        "outbox_requeued": int(result.get("outbox_requeued", 0)),
    }
    if any(counts.values()):
        logger.info("reconciled counts=%s", counts)
    return counts


def run_reconciler() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stopping = False

    def handle_stop(signum: int, frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)
    logger.info("reconciler_started")
    while not stopping:
        try:
            reconcile_once(settings)
        except Exception as exc:
            logger.error("reconciler_error error_type=%s", type(exc).__name__)
        time.sleep(settings.reconcile_interval_seconds)
    logger.info("reconciler_stopped")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconcile stale ingestion leases")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args()
    configure_logging(get_settings().log_level)
    if args.once:
        counts = reconcile_once()
        print(counts)
        return
    run_reconciler()


if __name__ == "__main__":
    main()
