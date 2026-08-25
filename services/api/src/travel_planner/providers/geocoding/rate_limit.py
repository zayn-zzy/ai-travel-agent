"""Compatibility exports for the shared provider rate-limit boundary."""

from typing import TypeAlias

from travel_planner.providers.rate_limit import (
    ProviderRateLimiter,
    RateLimitDecision,
    RedisScriptClient,
    RedisTokenBucketRateLimiter,
)

GeocodingRateLimiter: TypeAlias = ProviderRateLimiter

__all__ = [
    "GeocodingRateLimiter",
    "RateLimitDecision",
    "RedisScriptClient",
    "RedisTokenBucketRateLimiter",
]
