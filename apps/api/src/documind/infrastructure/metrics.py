"""Low-cardinality in-process metrics with a Prometheus text exposition."""

import re
import threading
from collections import defaultdict

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def normalize_path(path: str) -> str:
    return _UUID_RE.sub("{id}", path)


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._http: dict[tuple[str, str, str], int] = defaultdict(int)
        self._jobs: dict[str, int] = defaultdict(int)
        self._events: dict[str, int] = defaultdict(int)

    def record_http(self, method: str, path: str, status: int) -> None:
        key = (method.upper(), normalize_path(path), str(status))
        with self._lock:
            self._http[key] += 1

    def record_job(self, outcome: str) -> None:
        with self._lock:
            self._jobs[outcome] += 1

    def record_event(self, name: str) -> None:
        with self._lock:
            self._events[name] += 1

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            lines.append(
                "# HELP documind_http_requests_total HTTP requests by method, route and status"
            )
            lines.append("# TYPE documind_http_requests_total counter")
            for (method, route, status), count in sorted(self._http.items()):
                lines.append(
                    "documind_http_requests_total"
                    f'{{method="{method}",route="{route}",status="{status}"}} {count}'
                )
            lines.append("# HELP documind_ingestion_jobs_total Ingestion outcomes")
            lines.append("# TYPE documind_ingestion_jobs_total counter")
            for outcome, count in sorted(self._jobs.items()):
                lines.append(f'documind_ingestion_jobs_total{{outcome="{outcome}"}} {count}')
            lines.append("# HELP documind_events_total Internal safety events")
            lines.append("# TYPE documind_events_total counter")
            for name, count in sorted(self._events.items()):
                lines.append(f'documind_events_total{{event="{name}"}} {count}')
        return "\n".join(lines) + "\n"


metrics = Metrics()
