"""Per-user sliding-window rate limiting (in-process; single-instance limitation)."""

import threading
import time
from collections import defaultdict, deque

from documind.api.errors import AppError
from documind.settings import Settings


class SlidingWindowLimiter:
    def __init__(self, *, limit: int, window_seconds: int) -> None:
        self._limit = limit
        self._window = float(window_seconds)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            cutoff = now - self._window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._limit:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter: SlidingWindowLimiter | None = None
_limiter_settings: tuple[int, int] | None = None
_limiter_lock = threading.Lock()


def _get_limiter(settings: Settings) -> SlidingWindowLimiter:
    global _limiter, _limiter_settings
    config = (settings.rate_limit_requests, settings.rate_limit_window_seconds)
    with _limiter_lock:
        if _limiter is None or _limiter_settings != config:
            _limiter = SlidingWindowLimiter(
                limit=config[0],
                window_seconds=config[1],
            )
            _limiter_settings = config
        return _limiter


def reset_rate_limiter() -> None:
    global _limiter, _limiter_settings
    with _limiter_lock:
        _limiter = None
        _limiter_settings = None


def enforce_rate_limit(user_id: str, settings: Settings) -> None:
    if not settings.rate_limit_enabled:
        return
    limiter = _get_limiter(settings)
    if not limiter.allow(f"user:{user_id}"):
        raise AppError(429, "rate_limited", "Too many requests; try again shortly")
