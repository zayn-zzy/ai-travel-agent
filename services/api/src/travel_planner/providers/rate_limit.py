"""Atomic Redis token-bucket limiting shared by external provider adapters."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

_TOKEN_BUCKET_SCRIPT = """
local rate = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local capacity = tonumber(ARGV[3])
local cost = tonumber(ARGV[4]) or 1
local current_time = redis.call('TIME')
local now = tonumber(current_time[1]) + tonumber(current_time[2]) / 1000000
local state = redis.call('HMGET', KEYS[1], 'tokens', 'updated_at')
local tokens = tonumber(state[1])
local updated_at = tonumber(state[2])

if tokens == nil or updated_at == nil then
    tokens = capacity
    updated_at = now
else
    local elapsed = math.max(0, now - updated_at)
    local refill = elapsed * (rate / window)
    tokens = math.min(capacity, tokens + refill)
end

local allowed = 0
local retry_after = 0
if tokens >= cost then
    tokens = tokens - cost
    allowed = 1
else
    retry_after = math.ceil((cost - tokens) * (window / rate))
    if retry_after < 1 then
        retry_after = 1
    end
end

redis.call('HSET', KEYS[1], 'tokens', tokens, 'updated_at', now)
redis.call('EXPIRE', KEYS[1], math.ceil(window * 2))
return {allowed, retry_after}
"""


class RateLimitBucket(str, Enum):
    """Code-owned Redis namespaces for independently metered operations."""

    GEOCODING = "provider:geocoding:rate:v1"
    PLACES_AUTOCOMPLETE = "provider:places:autocomplete:rate:v1"
    PLACES_SEARCH = "provider:places:search:rate:v1"
    PLACES_DETAILS = "provider:places:details:rate:v1"
    WEATHER_FORECAST = "provider:weather:forecast:rate:v1"
    WEATHER_CLIMATE = "provider:weather:climate:rate:v1"
    ROUTING_MATRIX = "provider:routing:matrix:rate:v1"


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """One bounded admission decision from the shared quota guard."""

    allowed: bool
    retry_after_seconds: int | None = None

    def __post_init__(self) -> None:
        if type(self.allowed) is not bool:
            raise TypeError("allowed must be a boolean")
        if self.allowed and self.retry_after_seconds is not None:
            raise ValueError("allowed rate-limit decision cannot include retry_after")
        if not self.allowed and (
            self.retry_after_seconds is None
            or isinstance(self.retry_after_seconds, bool)
            or self.retry_after_seconds < 1
            or self.retry_after_seconds > 86_400
        ):
            raise ValueError("rejected rate-limit decision requires bounded retry_after")


class ProviderRateLimiter(Protocol):
    """Narrow admission boundary checked before every real provider call."""

    async def acquire(self) -> RateLimitDecision:
        """Atomically consume one token or return a bounded retry delay."""
        ...


class WeightedProviderRateLimiter(Protocol):
    """Admission boundary for APIs metered by request elements."""

    async def acquire(self, *, cost: int) -> RateLimitDecision:
        """Atomically consume a bounded number of tokens."""
        ...


class RedisScriptClient(Protocol):
    """Small redis-py surface needed for one atomic Lua script."""

    async def eval(
        self,
        script: str,
        numkeys: int,
        *keys_and_args: str | int,
    ) -> object:
        """Evaluate an atomic server-side script."""
        ...


class RedisTokenBucketRateLimiter:
    """Share one Redis-clock token bucket across API and worker processes."""

    def __init__(
        self,
        client: RedisScriptClient,
        *,
        requests_per_window: int,
        window_seconds: int,
        burst_capacity: int,
        bucket: RateLimitBucket = RateLimitBucket.GEOCODING,
    ) -> None:
        if isinstance(requests_per_window, bool) or not 1 <= requests_per_window <= 1_000:
            raise ValueError("provider rate limit must be between 1 and 1000")
        if isinstance(window_seconds, bool) or not 1 <= window_seconds <= 3_600:
            raise ValueError("provider rate window must be between 1 and 3600 seconds")
        if (
            isinstance(burst_capacity, bool)
            or not 1 <= burst_capacity <= 100
            or burst_capacity > requests_per_window
        ):
            raise ValueError("provider rate burst must fit within the window budget")
        if not isinstance(bucket, RateLimitBucket):
            raise TypeError("provider rate-limit bucket must be code-owned")
        self._client = client
        self._requests_per_window = requests_per_window
        self._window_seconds = window_seconds
        self._burst_capacity = burst_capacity
        self._bucket = bucket

    async def acquire(self, *, cost: int = 1) -> RateLimitDecision:
        if isinstance(cost, bool) or not 1 <= cost <= self._burst_capacity:
            raise ValueError("provider rate-limit cost must fit within burst capacity")
        raw_decision = await self._client.eval(
            _TOKEN_BUCKET_SCRIPT,
            1,
            self._bucket.value,
            self._requests_per_window,
            self._window_seconds,
            self._burst_capacity,
            cost,
        )
        if not isinstance(raw_decision, (list, tuple)) or len(raw_decision) != 2:
            raise RuntimeError("Redis returned an invalid rate-limit decision")
        raw_allowed: object = raw_decision[0]
        raw_retry_after: object = raw_decision[1]
        if (
            not isinstance(raw_allowed, int)
            or isinstance(raw_allowed, bool)
            or raw_allowed not in {0, 1}
            or not isinstance(raw_retry_after, int)
            or isinstance(raw_retry_after, bool)
            or raw_retry_after < 0
        ):
            raise RuntimeError("Redis returned an invalid rate-limit decision")
        if raw_allowed == 1:
            if raw_retry_after != 0:
                raise RuntimeError("Redis returned an invalid rate-limit decision")
            return RateLimitDecision(allowed=True)
        if raw_retry_after < 1:
            raise RuntimeError("Redis returned an invalid rate-limit decision")
        return RateLimitDecision(
            allowed=False,
            retry_after_seconds=min(raw_retry_after, 86_400),
        )


__all__ = [
    "ProviderRateLimiter",
    "RateLimitBucket",
    "RateLimitDecision",
    "RedisScriptClient",
    "RedisTokenBucketRateLimiter",
    "WeightedProviderRateLimiter",
]
