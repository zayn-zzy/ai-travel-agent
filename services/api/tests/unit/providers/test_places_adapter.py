"""Deterministic tests for the Google Places adapter and shared quota buckets."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import quote
from uuid import UUID

import anyio
import httpx
import pytest
from pydantic import SecretStr

from travel_planner.providers.contracts import (
    GeoCircle,
    GeoPoint,
    PlaceAutocompleteRequest,
    PlaceAutocompleteResult,
    PlaceCategory,
    PlaceDetailsRequest,
    PlaceDetailsResult,
    PlaceDetailsStatus,
    PlaceSearchRequest,
    PlaceSearchResult,
    PriceLevel,
    ProviderError,
    ProviderErrorKind,
    ProviderReference,
    ProviderService,
)
from travel_planner.providers.google_maps import GOOGLE_MAPS_PROVIDER_ID
from travel_planner.providers.places.google import GooglePlacesAdapter
from travel_planner.providers.rate_limit import (
    RateLimitBucket,
    RateLimitDecision,
    RedisTokenBucketRateLimiter,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from travel_planner.providers.rate_limit import ProviderRateLimiter

NOW = datetime(2026, 8, 24, 8, 0, tzinfo=timezone.utc)
API_KEY_VALUE = "test-google-maps-api-key-123456"
FRESHNESS_SECONDS = 300
NEGATIVE_FRESHNESS_SECONDS = 60


class MutableUtcClock:
    """Controllable UTC clock for deterministic source freshness assertions."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class FakeRateLimiter:
    """Admission double with either one stable decision or an infrastructure error."""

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
    """Record requests and serve a deterministic sequence of JSON responses."""

    def __init__(
        self,
        *payloads: object,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        if not payloads:
            raise ValueError("at least one response payload is required")
        self.payloads = payloads
        self.status_code = status_code
        self.headers = headers or {}
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        response_index = min(len(self.requests), len(self.payloads) - 1)
        self.requests.append(request)
        return httpx.Response(
            self.status_code,
            json=self.payloads[response_index],
            headers=self.headers,
            request=request,
        )


class RawResponder:
    """Return an arbitrary body and content type for response hardening tests."""

    def __init__(
        self,
        content: bytes,
        *,
        content_type: str = "application/json",
    ) -> None:
        self.content = content
        self.content_type = content_type
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(
            200,
            content=self.content,
            headers={"content-type": self.content_type},
            request=request,
        )


class SlowResponder:
    """Cancelable transport used to prove the adapter's total timeout."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        await anyio.sleep(1)
        return httpx.Response(200, json={"suggestions": []}, request=request)


class FakeRedisScriptClient:
    """Queue Redis Lua values and retain the exact namespace supplied to EVAL."""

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
    autocomplete_rate_limiter: ProviderRateLimiter | None = None,
    search_rate_limiter: ProviderRateLimiter | None = None,
    details_rate_limiter: ProviderRateLimiter | None = None,
    timeout_seconds: float = 0.2,
    clock: Callable[[], datetime] | None = None,
) -> GooglePlacesAdapter:
    return GooglePlacesAdapter(
        api_key=SecretStr(API_KEY_VALUE),
        http_client=http_client,
        autocomplete_rate_limiter=autocomplete_rate_limiter or FakeRateLimiter(),
        search_rate_limiter=search_rate_limiter or FakeRateLimiter(),
        details_rate_limiter=details_rate_limiter or FakeRateLimiter(),
        timeout_seconds=timeout_seconds,
        freshness_seconds=FRESHNESS_SECONDS,
        negative_freshness_seconds=NEGATIVE_FRESHNESS_SECONDS,
        clock=clock or MutableUtcClock(),
    )


def _circle() -> GeoCircle:
    return GeoCircle(
        center=GeoPoint(latitude=35.0116, longitude=135.7681),
        radius_meters=2_000,
    )


def _prediction(
    external_id: str,
    *,
    name: str = "京都国立博物馆",
    secondary_text: str | None = "京都市东山区",
    types: tuple[str, ...] = ("museum", "tourist_attraction"),
) -> dict[str, object]:
    structured_format: dict[str, object] = {"mainText": {"text": name}}
    if secondary_text is not None:
        structured_format["secondaryText"] = {"text": secondary_text}
    return {
        "placePrediction": {
            "placeId": external_id,
            "structuredFormat": structured_format,
            "types": list(types),
        }
    }


def _place(
    external_id: str,
    *,
    name: str = "京都国立博物馆",
    types: tuple[str, ...] = ("museum", "tourist_attraction"),
    latitude: float = 34.9907,
    longitude: float = 135.773,
) -> dict[str, object]:
    return {
        "id": external_id,
        "displayName": {"text": name},
        "formattedAddress": "日本京都府京都市东山区",
        "location": {"latitude": latitude, "longitude": longitude},
        "types": list(types),
        "googleMapsUri": f"https://maps.google.com/?cid={quote(external_id, safe='')}",
    }


def _details_place(external_id: str) -> dict[str, object]:
    place = _place(external_id)
    place.update(
        {
            "attributions": [
                {
                    "provider": "Example place data",
                    "providerUri": "https://example.com/place-data",
                }
            ],
            "timeZone": {"id": "Asia/Tokyo"},
            "regularOpeningHours": {
                "periods": [
                    {
                        "open": {"day": 0, "hour": 9, "minute": 30},
                        "close": {"day": 0, "hour": 17, "minute": 0},
                    },
                    {
                        "open": {"day": 1, "hour": 22, "minute": 15},
                        "close": {"day": 2, "hour": 1, "minute": 30},
                    },
                ]
            },
            "priceLevel": "PRICE_LEVEL_EXPENSIVE",
            "rating": 4.7,
            "userRatingCount": 1234,
            "websiteUri": "https://example.com/museum",
            "internationalPhoneNumber": "+81 75-525-2473",
            "nationalPhoneNumber": "075-525-2473",
        }
    )
    return place


def _reference(
    external_id: str, *, provider_id: str = GOOGLE_MAPS_PROVIDER_ID
) -> ProviderReference:
    return ProviderReference(provider_id=provider_id, external_id=external_id)


def test_autocomplete_sends_session_bias_and_field_mask_then_deduplicates() -> None:
    """Autocomplete preserves relevance while sending one caller-owned billing session."""
    responder = JsonResponder(
        {
            "suggestions": [
                _prediction("museum-1"),
                _prediction("museum-1", name="供应商重复项"),
                _prediction(
                    "station-1",
                    name="京都站",
                    secondary_text=None,
                    types=("train_station",),
                ),
                {"queryPrediction": {"text": {"text": "ignored query"}}},
            ]
        }
    )
    autocomplete_limiter = FakeRateLimiter()
    search_limiter = FakeRateLimiter()
    details_limiter = FakeRateLimiter()
    session_id = UUID("018f91e0-25c8-7d82-a101-4a4f588d1201")
    request = PlaceAutocompleteRequest(
        input_text="京都",
        session_id=session_id,
        locale="ja-JP",
        region_code="GB",
        location_bias=_circle(),
        limit=2,
    )

    async def exercise() -> PlaceAutocompleteResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                autocomplete_rate_limiter=autocomplete_limiter,
                search_rate_limiter=search_limiter,
                details_rate_limiter=details_limiter,
            ).autocomplete_places(request)

    result = asyncio.run(exercise())

    assert tuple(item.reference.external_id for item in result.items) == (
        "museum-1",
        "station-1",
    )
    assert result.items[0].name_display == "京都国立博物馆"
    assert result.items[0].secondary_text == "京都市东山区"
    assert result.items[0].categories == (
        PlaceCategory.CULTURE,
        PlaceCategory.ATTRACTION,
    )
    assert result.items[1].secondary_text is None
    assert result.items[1].categories == (PlaceCategory.TRANSPORT,)
    assert result.source.retrieved_at == NOW
    assert result.source.expires_at == NOW + timedelta(seconds=FRESHNESS_SECONDS)
    assert result.source.provider_id == GOOGLE_MAPS_PROVIDER_ID
    assert tuple(item.text for item in result.source.attributions) == ("Google Maps",)
    assert all(item.source == result.source for item in result.items)

    assert autocomplete_limiter.calls == 1
    assert search_limiter.calls == 0
    assert details_limiter.calls == 0
    assert len(responder.requests) == 1
    outbound = responder.requests[0]
    assert outbound.method == "POST"
    assert outbound.url.path == "/v1/places:autocomplete"
    assert outbound.headers["x-goog-api-key"] == API_KEY_VALUE
    assert "*" not in outbound.headers["x-goog-fieldmask"]
    assert set(outbound.headers["x-goog-fieldmask"].split(",")) == {
        "suggestions.placePrediction.placeId",
        "suggestions.placePrediction.structuredFormat.mainText.text",
        "suggestions.placePrediction.structuredFormat.secondaryText.text",
        "suggestions.placePrediction.types",
    }
    assert json.loads(outbound.content) == {
        "input": "京都",
        "languageCode": "ja-JP",
        "sessionToken": str(session_id),
        "regionCode": "uk",
        "locationBias": {
            "circle": {
                "center": {"latitude": 35.0116, "longitude": 135.7681},
                "radius": 2000.0,
            }
        },
    }
    assert API_KEY_VALUE not in str(outbound.url)


def test_autocomplete_empty_result_uses_negative_freshness() -> None:
    """A valid empty prediction response stays distinguishable and briefly fresh."""
    responder = JsonResponder({"suggestions": []})

    async def exercise() -> PlaceAutocompleteResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).autocomplete_places(
                PlaceAutocompleteRequest(
                    input_text="不存在的地点",
                    session_id=UUID("018f91e0-25c8-7d82-a101-4a4f588d1202"),
                )
            )

    result = asyncio.run(exercise())
    assert result.items == ()
    assert result.source.expires_at == NOW + timedelta(seconds=NEGATIVE_FRESHNESS_SECONDS)


def test_text_search_filters_categories_after_requesting_a_bounded_candidate_set() -> None:
    """Text search keeps Google relevance but enforces the neutral category request locally."""
    responder = JsonResponder(
        {
            "places": [
                _place("restaurant-1", name="餐厅", types=("restaurant",)),
                _place("museum-1"),
                _place("museum-1", name="重复博物馆"),
                _place("museum-2", name="京都文化博物馆", types=("museum",)),
            ]
        }
    )
    request = PlaceSearchRequest(
        query="京都室内景点",
        locale="zh-CN",
        region_code="JP",
        location_bias=_circle(),
        categories=(PlaceCategory.CULTURE,),
        limit=2,
    )

    async def exercise() -> PlaceSearchResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).search_places(request)

    result = asyncio.run(exercise())

    assert tuple(item.reference.external_id for item in result.items) == (
        "museum-1",
        "museum-2",
    )
    assert all(PlaceCategory.CULTURE in item.categories for item in result.items)
    outbound = responder.requests[0]
    assert outbound.url.path == "/v1/places:searchText"
    assert "places.id" in outbound.headers["x-goog-fieldmask"]
    assert "places.displayName" in outbound.headers["x-goog-fieldmask"]
    assert "*" not in outbound.headers["x-goog-fieldmask"]
    body = json.loads(outbound.content)
    assert body["textQuery"] == request.query
    assert body["languageCode"] == request.locale
    assert body["regionCode"] == "JP"
    assert body["pageSize"] == 20
    assert "includedType" not in body
    assert body["locationBias"]["circle"]["radius"] == 2000.0


def test_nearby_search_maps_category_filters_and_rejects_unmatched_results() -> None:
    """Category-only search uses a hard circle and returns only requested neutral groups."""
    responder = JsonResponder(
        {
            "places": [
                _place("food-1", name="拉面店", types=("restaurant",)),
                _place("park-1", name="公园", types=("park",)),
                _place("museum-1", types=("museum",)),
            ]
        }
    )
    request = PlaceSearchRequest(
        query=None,
        region_code="JP",
        location_bias=_circle(),
        categories=(PlaceCategory.FOOD, PlaceCategory.NATURE),
        limit=3,
    )

    async def exercise() -> PlaceSearchResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).search_places(request)

    result = asyncio.run(exercise())

    assert tuple(item.reference.external_id for item in result.items) == ("food-1", "park-1")
    assert result.items[0].categories == (PlaceCategory.FOOD,)
    assert result.items[1].categories == (PlaceCategory.NATURE,)
    outbound = responder.requests[0]
    assert outbound.url.path == "/v1/places:searchNearby"
    body = json.loads(outbound.content)
    assert body["maxResultCount"] == 3
    assert body["regionCode"] == "JP"
    assert body["locationRestriction"]["circle"] == {
        "center": {"latitude": 35.0116, "longitude": 135.7681},
        "radius": 2000.0,
    }
    assert set(body["includedTypes"]) == {
        "bakery",
        "bar",
        "beach",
        "botanical_garden",
        "cafe",
        "hiking_area",
        "national_park",
        "nature_preserve",
        "park",
        "restaurant",
        "scenic_spot",
    }


def test_details_normalizes_all_fields_attribution_and_weekday_numbering() -> None:
    """Details map supplier fields, Sunday numbering, and overnight periods losslessly."""
    external_id = "place/id with ?"
    session_id = UUID("018f91e0-25c8-7d82-a101-4a4f588d1203")
    responder = JsonResponder(_details_place(external_id))
    request = PlaceDetailsRequest(
        reference=_reference(external_id),
        locale="ja-JP",
        autocomplete_session_id=session_id,
    )

    async def exercise() -> PlaceDetailsResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).get_place_details(request)

    result = asyncio.run(exercise())

    assert result.status is PlaceDetailsStatus.FOUND
    assert result.reference == request.reference
    assert result.place is not None
    place = result.place
    assert place.reference == request.reference
    assert place.name_display == "京都国立博物馆"
    assert place.formatted_address == "日本京都府京都市东山区"
    assert place.location == GeoPoint(latitude=34.9907, longitude=135.773)
    assert place.categories == (PlaceCategory.CULTURE, PlaceCategory.ATTRACTION)
    assert place.timezone == "Asia/Tokyo"
    assert place.price_level is PriceLevel.EXPENSIVE
    assert place.rating == Decimal("4.7")
    assert place.review_count == 1234
    assert str(place.website_url) == "https://example.com/museum"
    assert place.phone_number == "+81 75-525-2473"
    assert place.source == result.source
    assert str(place.source.source_url) == "https://maps.google.com/?cid=place%2Fid%20with%20%3F"
    assert tuple(item.text for item in place.source.attributions) == (
        "Google Maps",
        "Example place data",
    )
    assert str(place.source.attributions[1].url) == "https://example.com/place-data"
    assert place.regular_opening_hours is not None
    sunday, overnight = place.regular_opening_hours
    assert (sunday.opens_day, sunday.opens_at, sunday.closes_day, sunday.closes_at) == (
        6,
        time(9, 30),
        6,
        time(17, 0),
    )
    assert (overnight.opens_day, overnight.opens_at) == (0, time(22, 15))
    assert (overnight.closes_day, overnight.closes_at) == (1, time(1, 30))

    outbound = responder.requests[0]
    assert outbound.method == "GET"
    assert outbound.url.raw_path.startswith(b"/v1/places/place%2Fid%20with%20%3F")
    assert dict(outbound.url.params) == {
        "languageCode": "ja-JP",
        "sessionToken": str(session_id),
    }
    assert "regularOpeningHours" in outbound.headers["x-goog-fieldmask"]
    assert "rating" in outbound.headers["x-goog-fieldmask"]


@pytest.mark.parametrize(
    ("opening_hours", "expected_count"),
    [
        (None, None),
        ({"periods": []}, 0),
        ({"periods": [{"open": {"day": 0, "hour": 0, "minute": 0}}]}, 7),
    ],
)
def test_details_distinguishes_unknown_empty_and_always_open_hours(
    opening_hours: dict[str, object] | None,
    expected_count: int | None,
) -> None:
    """Unknown hours, known-empty hours, and canonical 24/7 hours remain distinct."""
    external_id = "hours-place"
    payload = _place(external_id)
    if opening_hours is not None:
        payload["regularOpeningHours"] = opening_hours
    responder = JsonResponder(payload)

    async def exercise() -> PlaceDetailsResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).get_place_details(
                PlaceDetailsRequest(reference=_reference(external_id))
            )

    result = asyncio.run(exercise())
    assert result.place is not None
    periods = result.place.regular_opening_hours
    if expected_count is None:
        assert periods is None
    else:
        assert periods is not None
        assert len(periods) == expected_count
    if expected_count == 7:
        assert tuple(period.opens_day for period in periods or ()) == tuple(range(7))
        assert all(period.opens_at == time(0, 0) for period in periods or ())
        assert tuple(period.closes_day for period in periods or ()) == (1, 2, 3, 4, 5, 6, 0)


def test_details_404_is_an_explicit_short_lived_not_found_result() -> None:
    """A supplier 404 is expected absence rather than an exceptional transport failure."""
    reference = _reference("missing-place")
    responder = JsonResponder({"error": "contains supplier internals"}, status_code=404)

    async def exercise() -> PlaceDetailsResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).get_place_details(
                PlaceDetailsRequest(reference=reference)
            )

    result = asyncio.run(exercise())
    assert result.status is PlaceDetailsStatus.NOT_FOUND
    assert result.reference == reference
    assert result.place is None
    assert result.source.expires_at == NOW + timedelta(seconds=NEGATIVE_FRESHNESS_SECONDS)


def test_details_rejects_a_foreign_reference_before_quota_or_network() -> None:
    """Opaque identifiers cannot accidentally cross from one provider into another."""
    responder = JsonResponder(_place("unused"))
    limiter = FakeRateLimiter()

    async def exercise() -> PlaceDetailsResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                details_rate_limiter=limiter,
            ).get_place_details(
                PlaceDetailsRequest(reference=_reference("foreign", provider_id="other_places"))
            )

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.service is ProviderService.PLACES
    assert captured.value.operation == "get_place_details"
    assert captured.value.kind is ProviderErrorKind.UNSUPPORTED
    assert limiter.calls == 0
    assert responder.requests == []


def test_timeout_is_sanitized_and_uses_only_the_autocomplete_limiter() -> None:
    """A hanging transport maps to a retryable timeout without exposing user input or keys."""
    responder = SlowResponder()
    autocomplete_limiter = FakeRateLimiter()
    secret_input = "private-place-query-987654"

    async def exercise() -> PlaceAutocompleteResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                autocomplete_rate_limiter=autocomplete_limiter,
                timeout_seconds=0.01,
            ).autocomplete_places(
                PlaceAutocompleteRequest(
                    input_text=secret_input,
                    session_id=UUID("018f91e0-25c8-7d82-a101-4a4f588d1204"),
                )
            )

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    error = captured.value
    assert error.service is ProviderService.PLACES
    assert error.operation == "autocomplete_places"
    assert error.kind is ProviderErrorKind.TIMEOUT
    assert error.retryable is True
    assert API_KEY_VALUE not in str(error)
    assert secret_input not in str(error)
    assert autocomplete_limiter.calls == 1
    assert len(responder.requests) == 1


def test_local_rate_limit_rejection_never_calls_places_api() -> None:
    """An exhausted shared search bucket fails fast with a bounded recovery delay."""
    responder = JsonResponder({"places": []})
    limiter = FakeRateLimiter(
        RateLimitDecision(allowed=False, retry_after_seconds=7),
    )

    async def exercise() -> PlaceSearchResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                search_rate_limiter=limiter,
            ).search_places(PlaceSearchRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.RATE_LIMITED
    assert captured.value.retry_after_seconds == 7
    assert limiter.calls == 1
    assert responder.requests == []


def test_rate_limiter_infrastructure_failure_fails_closed() -> None:
    """Redis failures cannot bypass admission or expose connection details."""
    responder = JsonResponder({"places": []})
    limiter = FakeRateLimiter(error=RuntimeError("redis://secret@redis.internal"))

    async def exercise() -> PlaceSearchResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(
                http_client=client,
                search_rate_limiter=limiter,
            ).search_places(PlaceSearchRequest(query="京都"))

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.UNAVAILABLE
    assert "secret" not in str(captured.value)
    assert responder.requests == []


@pytest.mark.parametrize(
    ("status_code", "expected_kind", "retry_after"),
    [
        (400, ProviderErrorKind.INVALID_REQUEST, None),
        (401, ProviderErrorKind.AUTHENTICATION, None),
        (403, ProviderErrorKind.PERMISSION_DENIED, None),
        (429, ProviderErrorKind.RATE_LIMITED, "11"),
        (503, ProviderErrorKind.UNAVAILABLE, None),
    ],
)
def test_http_errors_map_to_provider_neutral_categories(
    status_code: int,
    expected_kind: ProviderErrorKind,
    retry_after: str | None,
) -> None:
    """HTTP status and bounded retry policy remain hidden behind stable errors."""
    headers = {"retry-after": retry_after} if retry_after is not None else None
    responder = JsonResponder(
        {"error": {"message": f"supplier secret {API_KEY_VALUE}"}},
        status_code=status_code,
        headers=headers,
    )

    async def exercise() -> PlaceSearchResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).search_places(
                PlaceSearchRequest(query="private-query")
            )

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    error = captured.value
    assert error.kind is expected_kind
    assert error.retry_after_seconds == (11 if status_code == 429 else None)
    assert API_KEY_VALUE not in str(error)
    assert "private-query" not in str(error)
    assert API_KEY_VALUE not in str(responder.requests[0].url)
    assert responder.requests[0].headers["x-goog-api-key"] == API_KEY_VALUE


@pytest.mark.parametrize(
    ("content", "content_type"),
    [
        (b"not-json", "application/json"),
        (b"{}", "text/html"),
        (b'{"places":[{"id":"broken"}]}', "application/json"),
        (b" " * (1024 * 1024 + 1), "application/json"),
    ],
)
def test_malformed_or_oversized_provider_responses_fail_closed(
    content: bytes,
    content_type: str,
) -> None:
    """Untrusted response framing and schemas never become fabricated place facts."""
    responder = RawResponder(content, content_type=content_type)

    async def exercise() -> PlaceSearchResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).search_places(
                PlaceSearchRequest(query="京都")
            )

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.INVALID_RESPONSE


def test_details_response_must_match_the_requested_reference() -> None:
    """A valid supplier object for the wrong ID cannot silently replace the selected place."""
    responder = JsonResponder(_place("different-place"))

    async def exercise() -> PlaceDetailsResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder.handle)) as client:
            return await _adapter(http_client=client).get_place_details(
                PlaceDetailsRequest(reference=_reference("expected-place"))
            )

    with pytest.raises(ProviderError) as captured:
        asyncio.run(exercise())

    assert captured.value.kind is ProviderErrorKind.INVALID_RESPONSE


def test_each_places_operation_uses_an_independent_redis_bucket() -> None:
    """Autocomplete, search, and details cannot consume one another's Redis quota."""
    redis = FakeRedisScriptClient([1, 0], [1, 0], [1, 0])
    buckets = (
        RateLimitBucket.PLACES_AUTOCOMPLETE,
        RateLimitBucket.PLACES_SEARCH,
        RateLimitBucket.PLACES_DETAILS,
    )
    limiters = tuple(
        RedisTokenBucketRateLimiter(
            redis,
            requests_per_window=60,
            window_seconds=60,
            burst_capacity=5,
            bucket=bucket,
        )
        for bucket in buckets
    )

    async def exercise() -> tuple[RateLimitDecision, ...]:
        return tuple([await limiter.acquire() for limiter in limiters])

    decisions = asyncio.run(exercise())
    assert decisions == (RateLimitDecision(allowed=True),) * 3
    assert tuple(call[2][0] for call in redis.calls) == tuple(bucket.value for bucket in buckets)
    assert all(call[1] == 1 for call in redis.calls)
    assert all(call[2][1:] == (60, 60, 5, 1) for call in redis.calls)
