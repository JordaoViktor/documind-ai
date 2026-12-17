"""Per-user sliding-window rate limit (memory for single-instance, Redis for shared)."""

import logging
import threading
import time
import uuid
from collections import defaultdict, deque

import redis.asyncio as aioredis

from documind.api.errors import AppError
from documind.settings import Settings

logger = logging.getLogger("documind.rate_limit")

REDIS_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  return 0
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window) + 1)
return 1
"""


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


class RedisSlidingWindowLimiter:
    def __init__(self, *, url: str, limit: int, window_seconds: int) -> None:
        self._limit = limit
        self._window = float(window_seconds)
        self._client = aioredis.from_url(
            url,
            socket_connect_timeout=2,
            socket_timeout=2,
            decode_responses=True,
        )

    async def allow(self, key: str) -> bool:
        now = time.time()
        result = await self._client.eval(  # type: ignore[no-untyped-call]
            REDIS_SLIDING_WINDOW_SCRIPT,
            1,
            key,
            str(now),
            str(self._window),
            str(self._limit),
            f"{now}:{uuid.uuid4().hex}",
        )
        return int(result) == 1


_limiter: SlidingWindowLimiter | None = None
_limiter_settings: tuple[int, int] | None = None
_limiter_lock = threading.Lock()
_redis_limiter: RedisSlidingWindowLimiter | None = None
_redis_limiter_settings: tuple[str, int, int] | None = None


def _get_memory_limiter(settings: Settings) -> SlidingWindowLimiter:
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


def _get_redis_limiter(settings: Settings) -> RedisSlidingWindowLimiter:
    global _redis_limiter, _redis_limiter_settings
    config = (
        settings.redis_url,
        settings.rate_limit_requests,
        settings.rate_limit_window_seconds,
    )
    with _limiter_lock:
        if _redis_limiter is None or _redis_limiter_settings != config:
            _redis_limiter = RedisSlidingWindowLimiter(
                url=config[0],
                limit=config[1],
                window_seconds=config[2],
            )
            _redis_limiter_settings = config
        return _redis_limiter


def reset_rate_limiter() -> None:
    global _limiter, _limiter_settings, _redis_limiter, _redis_limiter_settings
    with _limiter_lock:
        _limiter = None
        _limiter_settings = None
        _redis_limiter = None
        _redis_limiter_settings = None


async def enforce_rate_limit(user_id: str, settings: Settings) -> None:
    if not settings.rate_limit_enabled:
        return
    key = f"documind:ratelimit:{user_id}"
    if settings.rate_limit_backend == "redis":
        try:
            allowed = await _get_redis_limiter(settings).allow(key)
        except Exception as exc:
            logger.warning("rate_limit_backend_error error_type=%s", type(exc).__name__)
            allowed = _get_memory_limiter(settings).allow(key)
    else:
        allowed = _get_memory_limiter(settings).allow(key)
    if not allowed:
        raise AppError(429, "rate_limited", "Too many requests; try again shortly")
