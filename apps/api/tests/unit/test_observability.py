"""Metrics, structured logging and rate limiter unit tests."""

import logging
from collections.abc import Iterator

import pytest

from documind.api.rate_limit import SlidingWindowLimiter
from documind.infrastructure.logging import (
    JsonFormatter,
    job_id_var,
    request_id_var,
)
from documind.infrastructure.metrics import Metrics, normalize_path


def test_normalize_path_replaces_uuids() -> None:
    normalized = normalize_path("/api/v1/workspaces/11111111-1111-4111-8111-111111111111/documents")
    assert normalized == "/api/v1/workspaces/{id}/documents"


def test_metrics_render_low_cardinality_counters() -> None:
    metrics = Metrics()
    metrics.record_http("GET", "/api/v1/workspaces/11111111-1111-4111-8111-111111111111", 200)
    metrics.record_job("completed")
    metrics.record_event("rate_limited")
    rendered = metrics.render()
    assert 'route="/api/v1/workspaces/{id}"' in rendered
    assert 'documind_ingestion_jobs_total{outcome="completed"} 1' in rendered
    assert 'documind_events_total{event="rate_limited"} 1' in rendered


def test_json_formatter_includes_context_and_hides_traceback() -> None:
    formatter = JsonFormatter()
    request_id_var.set("req-123")
    job_id_var.set("job-456")
    record = logging.LogRecord(
        name="documind.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="failed safely",
        args=(),
        exc_info=None,
    )
    payload = formatter.format(record)
    assert '"request_id": "req-123"' in payload
    assert '"job_id": "job-456"' in payload
    assert "Traceback" not in payload
    request_id_var.set(None)
    job_id_var.set(None)


def test_sliding_window_limiter_enforces_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(
        "documind.api.rate_limit.time.monotonic",
        lambda: clock[0],
    )
    limiter = SlidingWindowLimiter(limit=2, window_seconds=10)
    assert limiter.allow("user:1")
    assert limiter.allow("user:1")
    assert not limiter.allow("user:1")
    clock[0] += 11
    assert limiter.allow("user:1")


@pytest.fixture(autouse=True)
def _reset_context_vars() -> Iterator[None]:
    request_id_var.set(None)
    job_id_var.set(None)
    yield
    request_id_var.set(None)
    job_id_var.set(None)
