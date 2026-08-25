"""Owned runtime resources for the Open-Meteo Commercial adapter."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, cast

import httpx
from redis.asyncio import Redis

from travel_planner.providers.rate_limit import RateLimitBucket, RedisTokenBucketRateLimiter
from travel_planner.providers.weather.cache import RedisWeatherCache
from travel_planner.providers.weather.open_meteo import OpenMeteoWeatherAdapter

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from travel_planner.core.config import Settings
    from travel_planner.providers.contracts import WeatherProvider
    from travel_planner.providers.rate_limit import RedisScriptClient
    from travel_planner.providers.telemetry import ProviderTelemetry
    from travel_planner.providers.weather.cache import RedisDataStore


class WeatherConfigurationError(RuntimeError):
    """Raised when the commercial weather provider is not configured."""


@asynccontextmanager
async def create_weather_provider(
    settings: Settings,
    *,
    telemetry: ProviderTelemetry | None = None,
) -> AsyncIterator[WeatherProvider]:
    """Build one bounded provider and close its HTTP/Redis resources on exit."""
    api_key = settings.open_meteo_api_key
    if api_key is None:
        raise WeatherConfigurationError("weather provider is not configured")

    redis_client: Redis = Redis.from_url(
        settings.redis_url.get_secret_value(),
        decode_responses=False,
        max_connections=10,
        retry_on_timeout=False,
        socket_connect_timeout=settings.weather_redis_timeout_seconds,
        socket_timeout=settings.weather_redis_timeout_seconds,
    )
    redis_scripts = cast("RedisScriptClient", redis_client)

    def limiter(bucket: RateLimitBucket) -> RedisTokenBucketRateLimiter:
        return RedisTokenBucketRateLimiter(
            redis_scripts,
            requests_per_window=settings.weather_rate_limit_requests,
            window_seconds=settings.weather_rate_limit_window_seconds,
            burst_capacity=settings.weather_rate_limit_burst,
            bucket=bucket,
        )

    limits = httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30)
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            limits=limits,
            trust_env=False,
        ) as http_client:
            yield OpenMeteoWeatherAdapter(
                api_key=api_key,
                http_client=http_client,
                cache=RedisWeatherCache(cast("RedisDataStore", redis_client)),
                forecast_rate_limiter=limiter(RateLimitBucket.WEATHER_FORECAST),
                climate_rate_limiter=limiter(RateLimitBucket.WEATHER_CLIMATE),
                timeout_seconds=settings.weather_timeout_seconds,
                forecast_horizon_days=settings.weather_forecast_horizon_days,
                forecast_cache_ttl_seconds=settings.weather_forecast_cache_ttl_seconds,
                climate_cache_ttl_seconds=settings.weather_climate_cache_ttl_seconds,
                negative_cache_ttl_seconds=settings.weather_negative_cache_ttl_seconds,
                telemetry=telemetry,
            )
    finally:
        await redis_client.aclose()


__all__ = ["WeatherConfigurationError", "create_weather_provider"]
