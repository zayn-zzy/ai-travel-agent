"""Redis cache for the legally cacheable subset of geocoding results."""

from __future__ import annotations

import re
from typing import Annotated, Literal, Protocol

from pydantic import Field, ValidationError, model_validator

from travel_planner.providers.contracts import (
    GeocodeStatus,
    GeoPoint,
    ProviderDTO,
    ProviderReference,
    SourceMetadata,
)

_CACHE_NAMESPACE = "provider:geocoding:coordinates:v1"
_CACHE_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_MAX_CACHE_VALUE_BYTES = 64 * 1024
_MAX_CACHE_TTL_SECONDS = 30 * 24 * 60 * 60


class CachedGeocodeCandidate(ProviderDTO):
    """Only an opaque provider reference and coordinates are shared in Redis."""

    reference: ProviderReference
    location: GeoPoint


class GeocodingCacheEntry(ProviderDTO):
    """A versioned exact match containing only cache-permitted fields."""

    schema_version: Literal[1] = 1
    status: Literal[GeocodeStatus.MATCHED] = GeocodeStatus.MATCHED
    candidates: Annotated[
        tuple[CachedGeocodeCandidate, ...],
        Field(min_length=1, max_length=1),
    ]
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_cacheable_shape(self) -> GeocodingCacheEntry:
        if any(
            candidate.reference.provider_id != self.source.provider_id
            for candidate in self.candidates
        ):
            raise ValueError("cached coordinates and source provider must match")
        return self


class GeocodingCache(Protocol):
    """Narrow async cache boundary consumed by the geocoding adapter."""

    async def get(self, cache_digest: str) -> GeocodingCacheEntry | None:
        """Return one validated entry or None on a cache miss."""
        ...

    async def set(
        self,
        cache_digest: str,
        entry: GeocodingCacheEntry,
        *,
        ttl_seconds: int,
    ) -> None:
        """Store one normalized coordinate-only entry with a bounded TTL."""
        ...

    async def delete(self, cache_digest: str) -> None:
        """Remove a stale or no-longer-valid entry."""
        ...


class RedisDataStore(Protocol):
    """Small redis-py surface needed by the cache implementation."""

    async def get(self, name: str) -> object:
        """Read one value."""
        ...

    async def set(self, name: str, value: str, *, ex: int) -> object:
        """Set one expiring value."""
        ...

    async def delete(self, *names: str) -> object:
        """Delete one or more values."""
        ...


class RedisGeocodingCache:
    """Persist only normalized coordinates/references, never provider response bodies."""

    def __init__(self, client: RedisDataStore) -> None:
        self._client = client

    async def get(self, cache_digest: str) -> GeocodingCacheEntry | None:
        storage_key = _storage_key(cache_digest)
        raw_value = await self._client.get(storage_key)
        if raw_value is None:
            return None
        if isinstance(raw_value, bytes):
            if len(raw_value) > _MAX_CACHE_VALUE_BYTES:
                await self._client.delete(storage_key)
                return None
            payload: str | bytes = raw_value
        elif isinstance(raw_value, str):
            if len(raw_value.encode("utf-8")) > _MAX_CACHE_VALUE_BYTES:
                await self._client.delete(storage_key)
                return None
            payload = raw_value
        else:
            await self._client.delete(storage_key)
            return None

        try:
            return GeocodingCacheEntry.model_validate_json(payload)
        except (ValidationError, ValueError):
            await self._client.delete(storage_key)
            return None

    async def set(
        self,
        cache_digest: str,
        entry: GeocodingCacheEntry,
        *,
        ttl_seconds: int,
    ) -> None:
        if isinstance(ttl_seconds, bool) or not 1 <= ttl_seconds <= _MAX_CACHE_TTL_SECONDS:
            raise ValueError("geocoding cache TTL must be between 1 and 2592000")
        await self._client.set(
            _storage_key(cache_digest),
            entry.model_dump_json(),
            ex=ttl_seconds,
        )

    async def delete(self, cache_digest: str) -> None:
        await self._client.delete(_storage_key(cache_digest))


def _storage_key(cache_digest: str) -> str:
    if _CACHE_DIGEST_PATTERN.fullmatch(cache_digest) is None:
        raise ValueError("geocoding cache key must be a SHA-256 digest")
    return f"{_CACHE_NAMESPACE}:{cache_digest}"
