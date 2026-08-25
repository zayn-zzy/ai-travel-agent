"""Redis storage boundary for normalized, attributable weather results."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from travel_planner.providers.contracts import WeatherResult  # noqa: TC001

_CACHE_PREFIX = "provider:weather:result:v1:"
_MAX_CACHE_BYTES = 128 * 1024


class _CacheEnvelope(BaseModel):
    """Versioned cache payload containing no supplier response fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int = 1
    result: WeatherResult


class WeatherCache(Protocol):
    """Minimal cache port used by the weather adapter."""

    async def get(self, cache_digest: str) -> WeatherResult | None:
        """Return a normalized result or no entry."""
        ...

    async def set(
        self,
        cache_digest: str,
        result: WeatherResult,
        *,
        ttl_seconds: int,
    ) -> None:
        """Store one normalized result for a bounded lifetime."""
        ...

    async def delete(self, cache_digest: str) -> None:
        """Remove a stale or incompatible entry."""
        ...


class RedisDataStore(Protocol):
    """Small redis-py command surface needed by the cache."""

    async def get(self, name: str) -> object:
        """Read one string value."""
        ...

    async def set(self, name: str, value: str, *, ex: int) -> object:
        """Write one expiring string value."""
        ...

    async def delete(self, *names: str) -> object:
        """Delete string values."""
        ...


class RedisWeatherCache:
    """Persist only the neutral DTO, never the raw Open-Meteo payload."""

    def __init__(self, client: RedisDataStore) -> None:
        self._client = client

    async def get(self, cache_digest: str) -> WeatherResult | None:
        raw_value = await self._client.get(_cache_key(cache_digest))
        if raw_value is None:
            return None
        if isinstance(raw_value, bytes):
            if len(raw_value) > _MAX_CACHE_BYTES:
                raise ValueError("weather cache value is oversized")
            serialized = raw_value
        elif isinstance(raw_value, str):
            serialized = raw_value.encode("utf-8")
            if len(serialized) > _MAX_CACHE_BYTES:
                raise ValueError("weather cache value is oversized")
        else:
            raise ValueError("weather cache value has an invalid type")
        try:
            envelope = _CacheEnvelope.model_validate_json(serialized)
        except (UnicodeDecodeError, ValidationError, ValueError):
            raise ValueError("weather cache value is invalid") from None
        if envelope.schema_version != 1:
            raise ValueError("weather cache schema is unsupported")
        return envelope.result

    async def set(
        self,
        cache_digest: str,
        result: WeatherResult,
        *,
        ttl_seconds: int,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not 30 <= ttl_seconds <= 31_536_000:
            raise ValueError("weather cache TTL is outside the supported range")
        serialized = _CacheEnvelope(result=result).model_dump_json()
        if len(serialized.encode("utf-8")) > _MAX_CACHE_BYTES:
            raise ValueError("weather cache value is oversized")
        await self._client.set(_cache_key(cache_digest), serialized, ex=ttl_seconds)

    async def delete(self, cache_digest: str) -> None:
        await self._client.delete(_cache_key(cache_digest))


def _cache_key(cache_digest: str) -> str:
    invalid_character = any(character not in "0123456789abcdef" for character in cache_digest)
    if len(cache_digest) != 64 or invalid_character:
        raise ValueError("weather cache digest must be lowercase SHA-256")
    return f"{_CACHE_PREFIX}{cache_digest}"


__all__ = ["RedisDataStore", "RedisWeatherCache", "WeatherCache"]
