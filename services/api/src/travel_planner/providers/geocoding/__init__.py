"""Concrete geocoding adapters and their bounded runtime infrastructure."""

from travel_planner.providers.geocoding.cache import (
    CachedGeocodeCandidate,
    GeocodingCache,
    GeocodingCacheEntry,
    RedisGeocodingCache,
)
from travel_planner.providers.geocoding.factory import (
    GeocodingConfigurationError,
    create_geocoding_provider,
)
from travel_planner.providers.geocoding.google import (
    GoogleGeocodingAdapter,
)
from travel_planner.providers.geocoding.rate_limit import (
    GeocodingRateLimiter,
    RateLimitDecision,
    RedisTokenBucketRateLimiter,
)

__all__ = [
    "CachedGeocodeCandidate",
    "GeocodingCache",
    "GeocodingCacheEntry",
    "GeocodingConfigurationError",
    "GeocodingRateLimiter",
    "GoogleGeocodingAdapter",
    "RateLimitDecision",
    "RedisGeocodingCache",
    "RedisTokenBucketRateLimiter",
    "create_geocoding_provider",
]
