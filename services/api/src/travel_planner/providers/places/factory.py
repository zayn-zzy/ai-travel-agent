"""Owned runtime resources for the Google Places adapter."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, cast

import httpx
from redis.asyncio import Redis

from travel_planner.providers.places.google import GooglePlacesAdapter
from travel_planner.providers.rate_limit import (
    RateLimitBucket,
    RedisTokenBucketRateLimiter,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from travel_planner.core.config import Settings
    from travel_planner.providers.contracts import PlacesProvider
    from travel_planner.providers.rate_limit import RedisScriptClient
    from travel_planner.providers.telemetry import ProviderTelemetry


class PlacesConfigurationError(RuntimeError):
    """Raised when the concrete Places provider cannot be constructed safely."""


@asynccontextmanager
async def create_places_provider(
    settings: Settings,
    *,
    telemetry: ProviderTelemetry | None = None,
) -> AsyncIterator[PlacesProvider]:
    """Build one bounded adapter and close its HTTP/Redis resources on exit."""
    api_key = settings.google_maps_api_key
    if api_key is None:
        raise PlacesConfigurationError("places provider is not configured")

    redis_client: Redis = Redis.from_url(
        settings.redis_url.get_secret_value(),
        decode_responses=False,
        max_connections=10,
        retry_on_timeout=False,
        socket_connect_timeout=settings.places_redis_timeout_seconds,
        socket_timeout=settings.places_redis_timeout_seconds,
    )
    redis_scripts = cast("RedisScriptClient", redis_client)

    def limiter(bucket: RateLimitBucket) -> RedisTokenBucketRateLimiter:
        return RedisTokenBucketRateLimiter(
            redis_scripts,
            requests_per_window=settings.places_rate_limit_requests,
            window_seconds=settings.places_rate_limit_window_seconds,
            burst_capacity=settings.places_rate_limit_burst,
            bucket=bucket,
        )

    limits = httpx.Limits(
        max_connections=20,
        max_keepalive_connections=10,
        keepalive_expiry=30,
    )
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            limits=limits,
            trust_env=False,
        ) as http_client:
            yield GooglePlacesAdapter(
                api_key=api_key,
                http_client=http_client,
                autocomplete_rate_limiter=limiter(RateLimitBucket.PLACES_AUTOCOMPLETE),
                search_rate_limiter=limiter(RateLimitBucket.PLACES_SEARCH),
                details_rate_limiter=limiter(RateLimitBucket.PLACES_DETAILS),
                timeout_seconds=settings.places_timeout_seconds,
                freshness_seconds=settings.places_freshness_seconds,
                negative_freshness_seconds=settings.places_negative_freshness_seconds,
                telemetry=telemetry,
            )
    finally:
        await redis_client.aclose()


__all__ = ["PlacesConfigurationError", "create_places_provider"]
