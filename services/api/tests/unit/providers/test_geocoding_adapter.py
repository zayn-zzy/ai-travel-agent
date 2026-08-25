"""Deterministic tests for the Google geocoding adapter and Redis boundaries."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, cast

import anyio
import httpx
import pytest
from prometheus_client import CollectorRegistry, generate_latest
from pydantic import SecretStr

from travel_planner.observability.metrics import ObservabilityMetrics
from travel_planner.providers.contracts import (
    GeoCircle,
    GeocodeContentLevel,
    GeocodeGranularity,
    GeocodeRequest,
    GeocodeResult,
    GeocodeStatus,
    GeocodeTextOrigin,
    GeoPoint,
    ProviderError,
    ProviderErrorKind,
    ProviderReference,
    ProviderService,
    SourceMetadata,
)
from travel_planner.providers.geocoding.cache import (
    CachedGeocodeCandidate,
    GeocodingCacheEntry,
    RedisGeocodingCache,
)
from travel_planner.providers.geocoding.google import GoogleGeocodingAdapter
from travel_planner.providers.geocoding.rate_limit import (
    RateLimitDecision,
    RedisTokenBucketRateLimiter,
)
from travel_planner.providers.google_maps import GOOGLE_MAPS_PROVIDER_ID

if TYPE_CHECKING:
    from collections.abc import Callable

    from travel_planner.providers.geocoding.cache import GeocodingCache
    from travel_planner.providers.geocoding.rate_limit import GeocodingRateLimiter
    from travel_planner.providers.telemetry import ProviderTelemetry

NOW = datetime(2026, 8, 24, 8, 0, tzinfo=timezone.utc)
API_KEY_VALUE = "test-google-maps-api-key-123456"
CACHE_TTL_SECONDS = 300
_CACHE_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class MutableUtcClock:
    """Controllable aware UTC clock for freshness and expiry checks."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, *, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


class FakeGeocodingCache:
    """In-memory cache double that leaves expiry enforcement to the adapter."""

    def __init__(self) -> None:
        self.entries: dict[str, GeocodingCacheEntry] = {}
        self.get_calls: list[str] = []
        self.set_calls: list[tuple[str, GeocodingCacheEntry, int]] = []
        self.delete_calls: list[str] = []

    async def get(self, cache_digest: str) -> GeocodingCacheEntry | None:
        self.get_calls.append(cache_digest)
        return self.entries.get(cache_digest)

    async def set(
        self,
        cache_digest: str,
        entry: GeocodingCacheEntry,
        *,
        ttl_seconds: int,
    ) -> None:
        self.set_calls.append((cache_digest, entry, ttl_seconds))
        self.entries[cache_digest] = entry

    async def delete(self, cache_digest: str) -> None:
        self.delete_calls.append(cache_digest)
        self.entries.pop(cache_digest, None)


class FakeRateLimiter:
    """Admission double with an explicit decision or infrastructure failure."""

    def __init__(
        self,
        decision: RateLimitDecision | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.decision = decision or RateLimitDecision(allowed=True)
        self.error = error
        self.calls = 0

    async def acquire(self) -> RateLimitDecision:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.decision


class JsonResponder:
    """httpx transport handler serving a deterministic payload sequence."""

    def __init__(self, *payloads: dict[str, object]) -> None:
        if not payloads:
            raise ValueError("at least one response payload is required")
        self.payloads = payloads
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        response_index = min(len(self.requests), len(self.payloads) - 1)
        self.requests.append(request)
        return httpx.Response(
            200,
            json=self.payloads[response_index],
            headers={"content-type": "application/json; charset=utf-8"},
            request=request,
        )


class SlowResponder:
    """Cancelable transport handler used to prove the adapter's total timeout."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        await anyio.sleep(1)
        return httpx.Response(200, json=_google_response("ZERO_RESULTS"), request=request)


class HttpStatusResponder:
    """Transport handler for HTTP-level provider failures."""

    def __init__(self, status_code: int, *, retry_after: str | None = None) -> None:
        self.status_code = status_code
        self.retry_after = retry_after
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        headers = {"retry-after": self.retry_after} if self.retry_after is not None else {}
        return httpx.Response(
            self.status_code,
            headers=headers,
            request=request,
        )


class FakeRedisDataStore:
    """Minimal Redis string-command double for cache serialization tests."""

    def __init__(self, raw_value: object = None) -> None:
        self.raw_value = raw_value
        self.get_calls: list[str] = []
        self.set_calls: list[tuple[str, str, int]] = []
        self.delete_calls: list[tuple[str, ...]] = []

    async def get(self, name: str) -> object:
        self.get_calls.append(name)
        return self.raw_value

    async def set(self, name: str, value: str, *, ex: int) -> object:
        self.set_calls.append((name, value, ex))
        self.raw_value = value
        return True

    async def delete(self, *names: str) -> object:
        self.delete_calls.append(names)
        self.raw_value = None
        return len(names)


class FakeRedisScriptClient:
    """Queue Redis Lua return values and record the atomic eval invocation."""

    def __init__(self, *responses: object) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, int, tuple[str | int, ...]]] = []

    async def eval(
        self,
        script: str,
        numkeys: int,
        *keys_and_args: str | int,
    ) -> object:
        self.calls.append((script, numkeys, keys_and_args))
        if not self.responses:
            raise AssertionError("unexpected Redis eval")
        return self.responses.pop(0)


def _adapter(
    *,
    http_client: httpx.AsyncClient,
    cache: GeocodingCache,
    rate_limiter: GeocodingRateLimiter,
    clock: Callable[[], datetime],
    timeout_seconds: float = 0.2,
    telemetry: ProviderTelemetry | None = None,
) -> GoogleGeocodingAdapter:
    return GoogleGeocodingAdapter(
        api_key=SecretStr(API_KEY_VALUE),
        http_client=http_client,
        cache=cache,
        rate_limiter=rate_limiter,
        timeout_seconds=timeout_seconds,
        cache_ttl_seconds=CACHE_TTL_SECONDS,
        clock=clock,
        telemetry=telemetry,
    )


def _google_candidate(
    place_id: str,
    *,
    locality: str = "京都市",
    latitude: float = 35.0116,
    longitude: float = 135.7681,
    partial_match: bool = False,
    result_types: tuple[str, ...] = ("locality", "political"),
) -> dict[str, object]:
    return {
        "address_components": [
            {
                "long_name": locality,
                "short_name": locality,
                "types": ["locality", "political"],
            },
            {
                "long_name": "京都府",
                "short_name": "京都府",
                "types": ["administrative_area_level_1", "political"],
            },
            {
                "long_name": "日本",
                "short_name": "JP",
                "types": ["country", "political"],
            },
        ],
        "formatted_address": f"供应商地址 - 日本、京都府、{locality}",
        "geometry": {
            "location": {"lat": latitude, "lng": longitude},
            "location_type": "APPROXIMATE",
        },
        "partial_match": partial_match,
        "place_id": place_id,
        "types": list(result_types),
    }


def _google_response(
    status: str,
    *results: dict[str, object],
) -> dict[str, object]:
    return {"status": status, "results": list(results)}


def _source() -> SourceMetadata:
    return SourceMetadata(
        provider_id=GOOGLE_MAPS_PROVIDER_ID,
        retrieved_at=NOW,
        expires_at=NOW + timedelta(seconds=CACHE_TTL_SECONDS),
    )


def _cache_entry() -> GeocodingCacheEntry:
    return GeocodingCacheEntry(
        candidates=(
            CachedGeocodeCandidate(
                reference=ProviderReference(
                    provider_id=GOOGLE_MAPS_PROVIDER_ID,
                    external_id="cached-place",
                ),
                location=GeoPoint(latitude=35.0116, longitude=135.7681),
            ),
        ),
        source=_source(),
    )


def test_success_normalizes_one_candidate_and_sends_bounded_parameters() -> None:
    """A unique supplier result becomes one fully attributed neutral candidate."""
    responder = JsonResponder(_google_response("OK", _google_candidate("kyoto")))
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()
    clock = MutableUtcClock()
    registry = CollectorRegistry()
    metrics = ObservabilityMetrics(registry)
    request = GeocodeRequest(
        query="京都",
        locale="ja-JP",
        region_code="JP",
        location_bias=GeoCircle(
            center=GeoPoint(latitude=35.0116, longitude=135.7681),
            radius_meters=5_000,
        ),
    )

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=clock,
                telemetry=metrics,
            ).geocode(request)

    result = asyncio.run(exercise())
    assert hasattr(result, "status")
    assert result.status is GeocodeStatus.MATCHED
    candidate = result.candidates[0]
    assert candidate.reference.provider_id == GOOGLE_MAPS_PROVIDER_ID
    assert candidate.reference.external_id == "kyoto"
    assert candidate.name_display == "京都市"
    assert candidate.formatted_address == "供应商地址 - 日本、京都府、京都市"
    assert candidate.location == GeoPoint(latitude=35.0116, longitude=135.7681)
    assert candidate.granularity is GeocodeGranularity.CITY
    assert candidate.country_code == "JP"
    assert candidate.administrative_area == "京都府"
    assert candidate.locality == "京都市"
    assert candidate.content_level is GeocodeContentLevel.FULL
    assert candidate.text_origin is GeocodeTextOrigin.PROVIDER
    assert result.source.retrieved_at == NOW
    assert result.source.expires_at == NOW + timedelta(seconds=CACHE_TTL_SECONDS)
    assert tuple(item.text for item in result.source.attributions) == ("Google Maps",)

    assert limiter.calls == 1
    assert len(responder.requests) == 1
    sent_request = responder.requests[0]
    assert sent_request.method == "GET"
    assert sent_request.url.host == "maps.googleapis.com"
    assert sent_request.url.params["address"] == "京都"
    assert sent_request.url.params["language"] == "ja-JP"
    assert sent_request.url.params["region"] == "jp"
    assert "bounds" in sent_request.url.params
    assert sent_request.url.params["key"] == API_KEY_VALUE
    assert sent_request.headers["accept"] == "application/json"

    assert len(cache.set_calls) == 1
    cache_digest, cache_value, ttl_seconds = cache.set_calls[0]
    assert _CACHE_DIGEST_PATTERN.fullmatch(cache_digest)
    assert "京都" not in cache_digest
    assert API_KEY_VALUE not in cache_digest
    assert ttl_seconds == CACHE_TTL_SECONDS
    serialized_cache_value = cache_value.model_dump_json()
    assert "供应商地址" not in serialized_cache_value
    assert "京都市" not in serialized_cache_value

    metric_payload = generate_latest(registry).decode()
    assert 'provider_calls_total{operation="geocode",outcome="success"' in metric_payload
    assert 'provider_cache_events_total{operation="geocode",outcome="bypassed"' in metric_payload
    assert (
        'provider_cache_events_total{operation="geocode",outcome="write_success"' in metric_payload
    )
    assert (
        'provider_rate_limit_events_total{operation="geocode",outcome="allowed"' in metric_payload
    )


def test_zero_results_is_explicit_and_is_never_cached() -> None:
    """A normal empty answer remains attributable but is not stored under Google policy."""
    responder = JsonResponder(_google_response("ZERO_RESULTS"))
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()
    clock = MutableUtcClock()
    request = GeocodeRequest(query="不存在的目的地")

    async def exercise() -> tuple[GeocodeResult, GeocodeResult]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            adapter = _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=clock,
            )
            return await adapter.geocode(request), await adapter.geocode(request)

    first, second = asyncio.run(exercise())
    assert first.status is GeocodeStatus.NO_RESULT
    assert first.candidates == ()
    assert first.source.provider_id == GOOGLE_MAPS_PROVIDER_ID
    assert first.source.expires_at == NOW + timedelta(seconds=60)
    assert second.status is GeocodeStatus.NO_RESULT
    assert len(responder.requests) == 2
    assert limiter.calls == 2
    assert cache.set_calls == []


def test_multiple_unique_results_are_ambiguous_deduplicated_and_not_cached() -> None:
    """The adapter keeps bounded choices instead of silently selecting a destination."""
    first = _google_candidate("kyoto", locality="京都市")
    duplicate = _google_candidate("kyoto", locality="重复京都市")
    second = _google_candidate(
        "kyoto-prefecture",
        locality="京都府候选",
        latitude=35.021,
        longitude=135.755,
    )
    ignored_after_limit = _google_candidate(
        "kyoto-station",
        locality="京都站",
        latitude=34.9858,
        longitude=135.7588,
    )
    responder = JsonResponder(_google_response("OK", first, duplicate, second, ignored_after_limit))
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()
    request = GeocodeRequest(query="京都", max_results=2)

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=MutableUtcClock(),
            ).geocode(request)

    result = asyncio.run(exercise())
    assert result.status is GeocodeStatus.AMBIGUOUS
    assert tuple(item.reference.external_id for item in result.candidates) == (
        "kyoto",
        "kyoto-prefecture",
    )
    assert cache.set_calls == []


def test_partial_unique_match_is_returned_but_not_cached() -> None:
    """A supplier-declared partial match cannot become a reusable exact coordinate."""
    responder = JsonResponder(
        _google_response("OK", _google_candidate("partial-kyoto", partial_match=True))
    )
    cache = FakeGeocodingCache()

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=FakeRateLimiter(),
                clock=MutableUtcClock(),
            ).geocode(GeocodeRequest(query="京都附近"))

    result = asyncio.run(exercise())
    assert result.status is GeocodeStatus.MATCHED
    assert result.candidates[0].partial_match is True
    assert cache.set_calls == []


def test_timeout_is_sanitized_retryable_and_not_cached() -> None:
    """The total adapter deadline maps a hanging transport to the stable timeout kind."""
    responder = SlowResponder()
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=MutableUtcClock(),
                timeout_seconds=0.01,
            ).geocode(GeocodeRequest(query="超时目的地"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    error = captured.value
    assert error.service is ProviderService.GEOCODING
    assert error.operation == "geocode"
    assert error.kind is ProviderErrorKind.TIMEOUT
    assert error.retryable is True
    assert API_KEY_VALUE not in str(error)
    assert "超时目的地" not in str(error)
    assert len(responder.requests) == 1
    assert limiter.calls == 1
    assert cache.set_calls == []


def test_cache_hit_bypasses_quota_and_expired_entry_is_refetched() -> None:
    """Fresh coordinates avoid provider quota while stale coordinates are discarded."""
    responder = JsonResponder(
        _google_response("OK", _google_candidate("kyoto", latitude=35.0116)),
        _google_response("OK", _google_candidate("kyoto-new", latitude=35.02)),
    )
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()
    clock = MutableUtcClock()
    request = GeocodeRequest(query="用户输入的京都")

    cached_request = GeocodeRequest(
        query=request.query,
        accept_coordinates_only=True,
    )

    async def exercise() -> tuple[GeocodeResult, GeocodeResult, GeocodeResult]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            adapter = _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=clock,
            )
            fresh = await adapter.geocode(request)
            cached = await adapter.geocode(cached_request)
            clock.advance(seconds=CACHE_TTL_SECONDS + 1)
            refreshed = await adapter.geocode(cached_request)
            return fresh, cached, refreshed

    fresh, cached, refreshed = asyncio.run(exercise())
    assert fresh.candidates[0].content_level is GeocodeContentLevel.FULL
    cached_candidate = cached.candidates[0]
    assert cached_candidate.reference.external_id == "kyoto"
    assert cached_candidate.location.latitude == 35.0116
    assert cached_candidate.name_display == request.query
    assert cached_candidate.formatted_address is None
    assert cached_candidate.granularity is GeocodeGranularity.UNKNOWN
    assert cached_candidate.content_level is GeocodeContentLevel.COORDINATES_ONLY
    assert cached_candidate.text_origin is GeocodeTextOrigin.USER_INPUT
    assert cached_candidate.partial_match is False
    assert cached_candidate.country_code is None
    assert cached_candidate.administrative_area is None
    assert cached_candidate.locality is None
    assert "供应商地址" not in cached.model_dump_json()

    assert refreshed.candidates[0].reference.external_id == "kyoto-new"
    assert refreshed.candidates[0].location.latitude == 35.02
    assert len(responder.requests) == 2
    assert limiter.calls == 2
    assert len(cache.set_calls) == 2
    assert cache.delete_calls == [cache.get_calls[0]]


def test_full_content_request_bypasses_an_existing_coordinate_cache() -> None:
    """The safe default performs a live lookup when full supplier text is required."""
    responder = JsonResponder(_google_response("OK", _google_candidate("kyoto")))
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()
    request = GeocodeRequest(query="京都")
    assert request.accept_coordinates_only is False

    async def exercise() -> tuple[GeocodeResult, GeocodeResult]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            adapter = _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=MutableUtcClock(),
            )
            return await adapter.geocode(request), await adapter.geocode(request)

    first, second = asyncio.run(exercise())
    assert first.candidates[0].content_level is GeocodeContentLevel.FULL
    assert second.candidates[0].content_level is GeocodeContentLevel.FULL
    assert cache.get_calls == []
    assert len(cache.set_calls) == 2
    assert len(responder.requests) == 2
    assert limiter.calls == 2


@pytest.mark.parametrize(
    "variant",
    [
        GeocodeRequest(query="东京"),
        GeocodeRequest(query="京都", locale="ja-JP"),
        GeocodeRequest(query="京都", region_code="US"),
        GeocodeRequest(
            query="京都",
            location_bias=GeoCircle(
                center=GeoPoint(latitude=35.0, longitude=135.0),
                radius_meters=1_000,
            ),
        ),
        GeocodeRequest(query="京都", max_results=2),
    ],
)
def test_cache_key_isolates_every_request_dimension(variant: GeocodeRequest) -> None:
    """Query policy fields cannot collide in the opaque cache namespace."""
    responder = JsonResponder(_google_response("OK", _google_candidate("place")))
    cache = FakeGeocodingCache()
    limiter = FakeRateLimiter()
    base_request = GeocodeRequest(query="京都")

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            adapter = _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=limiter,
                clock=MutableUtcClock(),
            )
            await adapter.geocode(base_request)
            await adapter.geocode(variant)

    asyncio.run(exercise())
    assert len(responder.requests) == 2
    assert limiter.calls == 2
    assert len(cache.set_calls) == 2
    first_digest, second_digest = (call[0] for call in cache.set_calls)
    assert first_digest != second_digest
    assert _CACHE_DIGEST_PATTERN.fullmatch(first_digest)
    assert _CACHE_DIGEST_PATTERN.fullmatch(second_digest)
    assert base_request.query not in first_digest
    assert variant.query not in second_digest
    assert API_KEY_VALUE not in first_digest
    assert API_KEY_VALUE not in second_digest


def test_local_rate_limit_rejection_never_calls_google() -> None:
    """An exhausted shared bucket fails fast with a bounded retry delay."""
    responder = JsonResponder(_google_response("OK", _google_candidate("unused")))
    limiter = FakeRateLimiter(
        RateLimitDecision(allowed=False, retry_after_seconds=7),
    )

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=FakeGeocodingCache(),
                rate_limiter=limiter,
                clock=MutableUtcClock(),
            ).geocode(GeocodeRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.RATE_LIMITED
    assert captured.value.retry_after_seconds == 7
    assert responder.requests == []
    assert limiter.calls == 1


def test_rate_limiter_infrastructure_failure_is_unavailable() -> None:
    """Redis admission failures cannot bypass quotas or leak their exception."""
    responder = JsonResponder(_google_response("OK", _google_candidate("unused")))
    limiter = FakeRateLimiter(error=RuntimeError("redis://secret@redis"))

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=FakeGeocodingCache(),
                rate_limiter=limiter,
                clock=MutableUtcClock(),
            ).geocode(GeocodeRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.UNAVAILABLE
    assert "secret" not in str(captured.value)
    assert responder.requests == []


@pytest.mark.parametrize(
    ("google_status", "expected_kind"),
    [
        ("OVER_QUERY_LIMIT", ProviderErrorKind.RATE_LIMITED),
        ("OVER_DAILY_LIMIT", ProviderErrorKind.QUOTA_EXHAUSTED),
        ("REQUEST_DENIED", ProviderErrorKind.PERMISSION_DENIED),
        ("INVALID_REQUEST", ProviderErrorKind.INVALID_REQUEST),
        ("UNKNOWN_ERROR", ProviderErrorKind.UNAVAILABLE),
        ("NEW_UNKNOWN_STATUS", ProviderErrorKind.INVALID_RESPONSE),
    ],
)
def test_google_status_errors_map_to_stable_categories(
    google_status: str,
    expected_kind: ProviderErrorKind,
) -> None:
    """Supplier strings never cross the provider-neutral error boundary."""
    responder = JsonResponder(_google_response(google_status))
    cache = FakeGeocodingCache()

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=cache,
                rate_limiter=FakeRateLimiter(),
                clock=MutableUtcClock(),
            ).geocode(GeocodeRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is expected_kind
    assert google_status not in str(captured.value)
    assert cache.set_calls == []


@pytest.mark.parametrize(
    "payload",
    [
        _google_response("OK"),
        _google_response("ZERO_RESULTS", _google_candidate("impossible")),
        {
            "status": "OK",
            "results": [
                {
                    **_google_candidate("broken"),
                    "geometry": {"location": {"lat": "35.0", "lng": 135.0}},
                }
            ],
        },
    ],
)
def test_inconsistent_or_malformed_payload_is_invalid_response(
    payload: dict[str, object],
) -> None:
    """Malformed provider data fails closed rather than fabricating a destination."""
    responder = JsonResponder(payload)

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=FakeGeocodingCache(),
                rate_limiter=FakeRateLimiter(),
                clock=MutableUtcClock(),
            ).geocode(GeocodeRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.INVALID_RESPONSE


@pytest.mark.parametrize(
    ("retry_after", "expected_retry_after"),
    [("12", 12), ("0", None), ("not-seconds", None), ("999999", None)],
)
def test_http_429_parses_only_bounded_retry_after(
    retry_after: str,
    expected_retry_after: int | None,
) -> None:
    """Only a safe integer Retry-After value reaches recovery policy."""
    responder = HttpStatusResponder(429, retry_after=retry_after)

    async def exercise() -> GeocodeResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                cache=FakeGeocodingCache(),
                rate_limiter=FakeRateLimiter(),
                clock=MutableUtcClock(),
            ).geocode(GeocodeRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.RATE_LIMITED
    assert captured.value.retry_after_seconds == expected_retry_after


def test_redis_cache_round_trip_stores_only_coordinate_subset() -> None:
    """The Redis codec retains permitted coordinates and an opaque reference only."""
    redis = FakeRedisDataStore()
    cache = RedisGeocodingCache(redis)
    digest = "a" * 64
    entry = _cache_entry()

    async def exercise() -> GeocodingCacheEntry | None:
        await cache.set(digest, entry, ttl_seconds=CACHE_TTL_SECONDS)
        return await cache.get(digest)

    restored = asyncio.run(exercise())
    assert restored == entry
    assert len(redis.set_calls) == 1
    storage_key, serialized, ttl_seconds = redis.set_calls[0]
    assert storage_key == f"provider:geocoding:coordinates:v1:{digest}"
    assert ttl_seconds == CACHE_TTL_SECONDS
    assert "cached-place" in serialized
    assert "供应商地址" not in serialized
    assert "京都" not in serialized


@pytest.mark.parametrize(
    "raw_value",
    [
        "not-json",
        b'{"schema_version":1}',
        object(),
        "x" * (64 * 1024 + 1),
    ],
)
def test_redis_cache_deletes_corrupt_or_oversized_values(raw_value: object) -> None:
    """Untrusted Redis bytes never become provider facts or poison later reads."""
    redis = FakeRedisDataStore(raw_value)
    cache = RedisGeocodingCache(redis)
    digest = "b" * 64

    restored = asyncio.run(cache.get(digest))

    assert restored is None
    assert redis.delete_calls == [(f"provider:geocoding:coordinates:v1:{digest}",)]


def test_redis_token_bucket_parses_atomic_decisions_and_bounds_retry() -> None:
    """Redis Lua results become strict decisions with a safe maximum delay."""
    redis = FakeRedisScriptClient([1, 0], [0, 7], [0, 100_000])
    limiter = RedisTokenBucketRateLimiter(
        redis,
        requests_per_window=50,
        window_seconds=60,
        burst_capacity=5,
    )

    async def exercise() -> tuple[RateLimitDecision, RateLimitDecision, RateLimitDecision]:
        return await limiter.acquire(), await limiter.acquire(), await limiter.acquire()

    allowed, rejected, bounded = asyncio.run(exercise())
    assert allowed == RateLimitDecision(allowed=True)
    assert rejected == RateLimitDecision(allowed=False, retry_after_seconds=7)
    assert bounded == RateLimitDecision(allowed=False, retry_after_seconds=86_400)
    assert len(redis.calls) == 3
    script, numkeys, keys_and_args = redis.calls[0]
    assert "redis.call('TIME')" in script
    assert "redis.call('HMGET'" in script
    assert "redis.call('HSET'" in script
    assert numkeys == 1
    assert keys_and_args == ("provider:geocoding:rate:v1", 50, 60, 5, 1)


def test_rate_limit_decision_rejects_non_boolean_and_unbounded_retry() -> None:
    """Admission results cannot exploit bool/int coercion or exceed ProviderError bounds."""
    with pytest.raises(TypeError, match="boolean"):
        RateLimitDecision(allowed=cast("bool", 1))
    with pytest.raises(ValueError, match="bounded retry_after"):
        RateLimitDecision(allowed=False, retry_after_seconds=86_401)


@pytest.mark.parametrize("burst_capacity", [0, 6, 101, True])
def test_redis_token_bucket_rejects_invalid_burst_capacity(
    burst_capacity: int,
) -> None:
    """A process cannot configure a burst above its bounded window budget."""
    with pytest.raises(ValueError, match="burst"):
        RedisTokenBucketRateLimiter(
            FakeRedisScriptClient(),
            requests_per_window=5,
            window_seconds=60,
            burst_capacity=burst_capacity,
        )


@pytest.mark.parametrize(
    "raw_decision",
    [
        None,
        [1],
        [True, 0],
        [1, 1],
        [0, 0],
        ["1", 0],
        [0, -1],
    ],
)
def test_redis_token_bucket_rejects_malformed_decisions(raw_decision: object) -> None:
    """Unexpected Redis/Lua values fail closed instead of admitting a request."""
    limiter = RedisTokenBucketRateLimiter(
        FakeRedisScriptClient(raw_decision),
        requests_per_window=1,
        window_seconds=60,
        burst_capacity=1,
    )

    with pytest.raises(RuntimeError, match="invalid rate-limit decision"):
        asyncio.run(limiter.acquire())
