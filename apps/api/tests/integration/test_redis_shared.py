"""Shared Redis rate limiter and metrics integration tests."""

import uuid

import pytest
import redis

from documind.api.errors import AppError
from documind.api.rate_limit import (
    RedisSlidingWindowLimiter,
    enforce_rate_limit,
    reset_rate_limiter,
)
from documind.infrastructure.metrics import Metrics
from documind.settings import Settings


@pytest.mark.asyncio
async def test_redis_rate_limiter_is_shared_across_instances() -> None:
    settings = Settings(rate_limit_backend="redis", rate_limit_requests=2)
    key = f"documind:test:ratelimit:{uuid.uuid4().hex}"
    first = RedisSlidingWindowLimiter(
        url=settings.redis_url,
        limit=2,
        window_seconds=60,
    )
    second = RedisSlidingWindowLimiter(
        url=settings.redis_url,
        limit=2,
        window_seconds=60,
    )
    try:
        assert await first.allow(key) is True
        assert await first.allow(key) is True
        assert await second.allow(key) is False
    finally:
        redis.Redis.from_url(settings.redis_url).delete(key)
        await first._client.aclose()
        await second._client.aclose()


@pytest.mark.asyncio
async def test_enforce_rate_limit_redis_backend_returns_429() -> None:
    settings = Settings(rate_limit_backend="redis", rate_limit_requests=1)
    user_id = f"redis-limit-{uuid.uuid4().hex}"
    reset_rate_limiter()
    try:
        await enforce_rate_limit(user_id, settings)
        with pytest.raises(AppError) as exc:
            await enforce_rate_limit(user_id, settings)
        assert exc.value.code == "rate_limited"
    finally:
        redis.Redis.from_url(settings.redis_url).delete(f"documind:ratelimit:{user_id}")
        reset_rate_limiter()


def test_redis_metrics_are_shared_across_instances() -> None:
    URL = Settings().redis_url
    key = f"documind:test:metrics:{uuid.uuid4().hex}"
    first = Metrics(redis_url=URL, key=key)
    second = Metrics(redis_url=URL, key=key)
    try:
        first.record_http("GET", "/api/v1/workspaces/11111111-1111-4111-8111-111111111111", 200)
        first.record_job("completed")
        second.record_http("GET", "/api/v1/workspaces/11111111-1111-4111-8111-111111111111", 200)
        rendered = second.render()
        assert 'route="/api/v1/workspaces/{id}",status="200"} 2' in rendered
        assert 'outcome="completed"} 1' in rendered
    finally:
        redis.Redis.from_url(URL).delete(key)
