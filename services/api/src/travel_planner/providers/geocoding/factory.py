"""Owned runtime resources for the Google geocoding adapter."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, cast

import httpx
from redis.asyncio import Redis

from travel_planner.providers.geocoding.cache import RedisGeocodingCache
from travel_planner.providers.geocoding.google import GoogleGeocodingAdapter
from travel_planner.providers.geocoding.rate_limit import RedisTokenBucketRateLimiter

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from travel_planner.core.config import Settings
    from travel_planner.providers.contracts import GeocodingProvider
    from travel_planner.providers.geocoding.cache import RedisDataStore
    from travel_planner.providers.geocoding.rate_limit import RedisScriptClient
    from travel_planner.providers.telemetry import ProviderTelemetry


class GeocodingConfigurationError(RuntimeError):
    """Raised when the concrete provider cannot be constructed safely."""


@asynccontextmanager
async def create_geocoding_provider(
    settings: Settings,
    *,
    telemetry: ProviderTelemetry | None = None,
) -> AsyncIterator[GeocodingProvider]:
    """Build one bounded provider and close its HTTP/Redis resources on exit."""
    api_key = settings.google_maps_api_key
    if api_key is None:
        raise GeocodingConfigurationError("geocoding provider is not configured")

    redis_client: Redis = Redis.from_url(
        settings.redis_url.get_secret_value(),
        decode_responses=False,
        max_connections=10,
        retry_on_timeout=False,
        socket_connect_timeout=settings.geocoding_redis_timeout_seconds,
        socket_timeout=settings.geocoding_redis_timeout_seconds,
    )
    cache = RedisGeocodingCache(cast("RedisDataStore", redis_client))
    rate_limiter = RedisTokenBucketRateLimiter(
        cast("RedisScriptClient", redis_client),
        requests_per_window=settings.geocoding_rate_limit_requests,
        window_seconds=settings.geocoding_rate_limit_window_seconds,
        burst_capacity=settings.geocoding_rate_limit_burst,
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
            yield GoogleGeocodingAdapter(
                api_key=api_key,
                http_client=http_client,
                cache=cache,
                rate_limiter=rate_limiter,
                timeout_seconds=settings.geocoding_timeout_seconds,
                cache_ttl_seconds=settings.geocoding_cache_ttl_seconds,
                telemetry=telemetry,
            )
    finally:
        await redis_client.aclose()
