"""Low-cardinality metrics with memory and optional shared Redis backend."""

import logging
import re
import threading
from collections import defaultdict

import redis

logger = logging.getLogger("documind.metrics")

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def normalize_path(path: str) -> str:
    return _UUID_RE.sub("{id}", path)


class Metrics:
    def __init__(self, redis_url: str | None = None, key: str = "documind:metrics") -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = defaultdict(int)
        self._redis: redis.Redis[str] | None = None
        self._redis_key = key
        if redis_url:
            self._redis = redis.Redis.from_url(
                redis_url,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
            )

    def configure(self, redis_url: str | None) -> None:
        self._redis = None
        if redis_url:
            self._redis = redis.Redis.from_url(
                redis_url,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
            )

    def _incr(self, field: str) -> None:
        if self._redis is not None:
            try:
                self._redis.hincrby(self._redis_key, field, 1)
                return
            except redis.RedisError as exc:
                logger.warning("metrics_backend_error error_type=%s", type(exc).__name__)
        with self._lock:
            self._counts[field] += 1

    def record_http(self, method: str, path: str, status: int) -> None:
        field = f"http|{method.upper()}|{normalize_path(path)}|{status}"
        self._incr(field)

    def record_job(self, outcome: str) -> None:
        self._incr(f"job|{outcome}")

    def record_event(self, name: str) -> None:
        self._incr(f"event|{name}")

    def _snapshot(self) -> dict[str, int]:
        with self._lock:
            merged = dict(self._counts)
        if self._redis is not None:
            try:
                remote = self._redis.hgetall(self._redis_key)
                for field, value in remote.items():
                    merged[field] = merged.get(field, 0) + int(value)
            except (redis.RedisError, ValueError) as exc:
                logger.warning("metrics_backend_error error_type=%s", type(exc).__name__)
        return merged

    def render(self) -> str:
        counts = self._snapshot()
        lines = [
            "# HELP documind_http_requests_total HTTP requests by method, route and status",
            "# TYPE documind_http_requests_total counter",
        ]
        job_lines: list[str] = []
        event_lines: list[str] = []
        for field, count in sorted(counts.items()):
            parts = field.split("|")
            if parts[0] == "http" and len(parts) == 4:
                method, route, status = parts[1], parts[2], parts[3]
                lines.append(
                    "documind_http_requests_total"
                    f'{{method="{method}",route="{route}",status="{status}"}} {count}'
                )
            elif parts[0] == "job" and len(parts) == 2:
                job_lines.append(f'documind_ingestion_jobs_total{{outcome="{parts[1]}"}} {count}')
            elif parts[0] == "event" and len(parts) == 2:
                event_lines.append(f'documind_events_total{{event="{parts[1]}"}} {count}')
        lines += [
            "# HELP documind_ingestion_jobs_total Ingestion outcomes",
            "# TYPE documind_ingestion_jobs_total counter",
            *job_lines,
            "# HELP documind_events_total Internal safety events",
            "# TYPE documind_events_total counter",
            *event_lines,
        ]
        return "\n".join(lines) + "\n"


metrics = Metrics()
