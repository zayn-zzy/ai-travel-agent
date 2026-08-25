"""Owned runtime resources for the Google Routes matrix adapter."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, cast

import httpx
from redis.asyncio import Redis

from travel_planner.providers.rate_limit import RateLimitBucket, RedisTokenBucketRateLimiter
from travel_planner.providers.routing.google import GoogleRoutingAdapter

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from travel_planner.core.config import Settings
    from travel_planner.providers.contracts import RoutingProvider
    from travel_planner.providers.rate_limit import RedisScriptClient
    from travel_planner.providers.telemetry import ProviderTelemetry


class RoutingConfigurationError(RuntimeError):
    """Raised when the concrete route provider cannot be constructed safely."""


@asynccontextmanager
async def create_routing_provider(
    settings: Settings,
    *,
    telemetry: ProviderTelemetry | None = None,
) -> AsyncIterator[RoutingProvider]:
    """Build one bounded adapter and close its HTTP/Redis resources on exit."""
    api_key = settings.google_maps_api_key
    if api_key is None:
        raise RoutingConfigurationError("routing provider is not configured")

    redis_client: Redis = Redis.from_url(
        settings.redis_url.get_secret_value(),
        decode_responses=False,
        max_connections=10,
        retry_on_timeout=False,
        socket_connect_timeout=settings.routing_redis_timeout_seconds,
        socket_timeout=settings.routing_redis_timeout_seconds,
    )
    rate_limiter = RedisTokenBucketRateLimiter(
        cast("RedisScriptClient", redis_client),
        requests_per_window=settings.routing_rate_limit_elements,
        window_seconds=settings.routing_rate_limit_window_seconds,
        burst_capacity=settings.routing_rate_limit_burst_elements,
        bucket=RateLimitBucket.ROUTING_MATRIX,
    )
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30)
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            limits=limits,
            trust_env=False,
        ) as http_client:
            yield GoogleRoutingAdapter(
                api_key=api_key,
                http_client=http_client,
                rate_limiter=rate_limiter,
                timeout_seconds=settings.routing_timeout_seconds,
                result_freshness_seconds=settings.routing_result_freshness_seconds,
                max_elements_per_http_call=settings.routing_max_elements_per_http_call,
                max_elements_per_request=settings.routing_rate_limit_burst_elements,
                telemetry=telemetry,
            )
    finally:
        await redis_client.aclose()


__all__ = ["RoutingConfigurationError", "create_routing_provider"]
