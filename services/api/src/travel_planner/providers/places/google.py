"""Google Places API (New) adapter behind provider-neutral contracts."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from datetime import time as local_time
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, TypeVar
from urllib.parse import quote

import anyio
import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, ValidationError

from travel_planner.providers.contracts import (
    Attribution,
    GeoCircle,
    GeoPoint,
    OpeningPeriod,
    PlaceAutocompleteRequest,
    PlaceAutocompleteResult,
    PlaceCategory,
    PlaceDetails,
    PlaceDetailsRequest,
    PlaceDetailsResult,
    PlaceDetailsStatus,
    PlaceSearchRequest,
    PlaceSearchResult,
    PlaceSuggestion,
    PlaceSummary,
    PriceLevel,
    ProviderError,
    ProviderErrorKind,
    ProviderReference,
    ProviderService,
    SourceMetadata,
)
from travel_planner.providers.google_maps import (
    GOOGLE_MAPS_ATTRIBUTION,
    GOOGLE_MAPS_PROVIDER_ID,
)
from travel_planner.providers.telemetry import (
    NOOP_PROVIDER_TELEMETRY,
    ProviderCallOutcome,
    ProviderOperation,
    ProviderRateLimitOutcome,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from travel_planner.providers.rate_limit import ProviderRateLimiter
    from travel_planner.providers.telemetry import ProviderTelemetry

logger = logging.getLogger(__name__)

_GOOGLE_PLACES_ROOT = "https://places.googleapis.com/v1"
_AUTOCOMPLETE_URL = f"{_GOOGLE_PLACES_ROOT}/places:autocomplete"
_TEXT_SEARCH_URL = f"{_GOOGLE_PLACES_ROOT}/places:searchText"
_NEARBY_SEARCH_URL = f"{_GOOGLE_PLACES_ROOT}/places:searchNearby"
_MAX_RESPONSE_BYTES = 1024 * 1024
_AUTOCOMPLETE_FIELD_MASK = ",".join(
    (
        "suggestions.placePrediction.placeId",
        "suggestions.placePrediction.structuredFormat.mainText.text",
        "suggestions.placePrediction.structuredFormat.secondaryText.text",
        "suggestions.placePrediction.types",
    )
)
_SEARCH_FIELD_MASK = ",".join(
    (
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.location",
        "places.types",
        "places.googleMapsUri",
        "places.attributions",
    )
)
_DETAILS_FIELD_MASK = ",".join(
    (
        "id",
        "displayName",
        "formattedAddress",
        "location",
        "types",
        "googleMapsUri",
        "attributions",
        "timeZone",
        "regularOpeningHours",
        "priceLevel",
        "rating",
        "userRatingCount",
        "websiteUri",
        "internationalPhoneNumber",
        "nationalPhoneNumber",
    )
)

_T = TypeVar("_T")


class _GoogleModel(BaseModel):
    """Strict bounded schema for supplier responses only."""

    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
    )


class _GoogleLocalizedText(_GoogleModel):
    text: Annotated[str, Field(min_length=1, max_length=500)]


class _GoogleStructuredFormat(_GoogleModel):
    main_text: _GoogleLocalizedText = Field(alias="mainText")
    secondary_text: _GoogleLocalizedText | None = Field(default=None, alias="secondaryText")


class _GooglePlacePrediction(_GoogleModel):
    place_id: Annotated[str, Field(min_length=1, max_length=512)] = Field(alias="placeId")
    structured_format: _GoogleStructuredFormat = Field(alias="structuredFormat")
    types: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=100)]],
        Field(max_length=50),
    ] = Field(default_factory=list)


class _GoogleSuggestion(_GoogleModel):
    place_prediction: _GooglePlacePrediction | None = Field(
        default=None,
        alias="placePrediction",
    )


class _GoogleAutocompleteResponse(_GoogleModel):
    suggestions: Annotated[list[_GoogleSuggestion], Field(max_length=5)] = Field(
        default_factory=list
    )


class _GoogleLocation(_GoogleModel):
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


class _GoogleAttribution(_GoogleModel):
    provider: Annotated[str, Field(min_length=1, max_length=500)]
    provider_uri: HttpUrl | None = Field(
        default=None,
        alias="providerUri",
    )


class _GoogleOpeningPoint(_GoogleModel):
    day: Annotated[int, Field(strict=True, ge=0, le=6)]
    hour: Annotated[int, Field(strict=True, ge=0, le=23)]
    minute: Annotated[int, Field(strict=True, ge=0, le=59)]


class _GoogleOpeningPeriod(_GoogleModel):
    open: _GoogleOpeningPoint
    close: _GoogleOpeningPoint | None = None


class _GoogleOpeningHours(_GoogleModel):
    periods: Annotated[list[_GoogleOpeningPeriod], Field(max_length=100)]


class _GoogleTimeZone(_GoogleModel):
    id: Annotated[str, Field(min_length=1, max_length=64)]


class _GooglePlace(_GoogleModel):
    id: Annotated[str, Field(min_length=1, max_length=512)]
    display_name: _GoogleLocalizedText = Field(alias="displayName")
    formatted_address: Annotated[str, Field(min_length=1, max_length=500)] | None = Field(
        default=None,
        alias="formattedAddress",
    )
    location: _GoogleLocation
    types: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=100)]],
        Field(max_length=50),
    ] = Field(default_factory=list)
    google_maps_uri: HttpUrl | None = Field(
        default=None,
        alias="googleMapsUri",
    )
    attributions: Annotated[list[_GoogleAttribution], Field(max_length=19)] = Field(
        default_factory=list
    )
    time_zone: _GoogleTimeZone | None = Field(default=None, alias="timeZone")
    regular_opening_hours: _GoogleOpeningHours | None = Field(
        default=None,
        alias="regularOpeningHours",
    )
    price_level: Annotated[str, Field(min_length=1, max_length=64)] | None = Field(
        default=None,
        alias="priceLevel",
    )
    rating: Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)] | None = None
    user_rating_count: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        default=None,
        alias="userRatingCount",
    )
    website_uri: HttpUrl | None = Field(
        default=None,
        alias="websiteUri",
    )
    international_phone_number: Annotated[str, Field(min_length=1, max_length=50)] | None = Field(
        default=None, alias="internationalPhoneNumber"
    )
    national_phone_number: Annotated[str, Field(min_length=1, max_length=50)] | None = Field(
        default=None,
        alias="nationalPhoneNumber",
    )


class _GoogleSearchResponse(_GoogleModel):
    places: Annotated[list[_GooglePlace], Field(max_length=20)] = Field(default_factory=list)


class GooglePlacesAdapter:
    """Normalize Places API (New) calls without leaking supplier types."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        http_client: httpx.AsyncClient,
        autocomplete_rate_limiter: ProviderRateLimiter,
        search_rate_limiter: ProviderRateLimiter,
        details_rate_limiter: ProviderRateLimiter,
        timeout_seconds: float,
        freshness_seconds: int,
        negative_freshness_seconds: int,
        clock: Callable[[], datetime] | None = None,
        telemetry: ProviderTelemetry | None = None,
    ) -> None:
        raw_api_key = api_key.get_secret_value()
        if not 20 <= len(raw_api_key) <= 255 or any(
            ord(character) < 33 for character in raw_api_key
        ):
            raise ValueError("Google Maps API key has an invalid format")
        if isinstance(timeout_seconds, bool) or not 0 < timeout_seconds <= 10:
            raise ValueError("places timeout must be between 0 and 10 seconds")
        if isinstance(freshness_seconds, bool) or not 30 <= freshness_seconds <= 86_400:
            raise ValueError("places freshness must be between 30 and 86400 seconds")
        if (
            isinstance(negative_freshness_seconds, bool)
            or not 30 <= negative_freshness_seconds <= 3_600
        ):
            raise ValueError("places negative freshness must be between 30 and 3600 seconds")
        self._api_key = api_key
        self._http_client = http_client
        self._rate_limiters: Mapping[ProviderOperation, ProviderRateLimiter] = {
            ProviderOperation.AUTOCOMPLETE_PLACES: autocomplete_rate_limiter,
            ProviderOperation.SEARCH_PLACES: search_rate_limiter,
            ProviderOperation.GET_PLACE_DETAILS: details_rate_limiter,
        }
        self._timeout_seconds = timeout_seconds
        self._freshness_seconds = freshness_seconds
        self._negative_freshness_seconds = negative_freshness_seconds
        self._clock = clock if clock is not None else _utc_now
        self._telemetry = telemetry if telemetry is not None else NOOP_PROVIDER_TELEMETRY

    async def autocomplete_places(
        self,
        request: PlaceAutocompleteRequest,
    ) -> PlaceAutocompleteResult:
        """Return ordered place predictions for one caller-owned session."""
        operation = ProviderOperation.AUTOCOMPLETE_PLACES
        await self._require_rate_limit_capacity(operation)
        return await self._observe(operation, lambda: self._autocomplete(request))

    async def search_places(self, request: PlaceSearchRequest) -> PlaceSearchResult:
        """Dispatch text or category-only search and normalize its results."""
        operation = ProviderOperation.SEARCH_PLACES
        await self._require_rate_limit_capacity(operation)
        return await self._observe(operation, lambda: self._search(request))

    async def get_place_details(self, request: PlaceDetailsRequest) -> PlaceDetailsResult:
        """Return one fully normalized place or an explicit not-found result."""
        operation = ProviderOperation.GET_PLACE_DETAILS
        if request.reference.provider_id != GOOGLE_MAPS_PROVIDER_ID:
            raise _provider_error(operation, ProviderErrorKind.UNSUPPORTED)
        await self._require_rate_limit_capacity(operation)
        return await self._observe(operation, lambda: self._details(request))

    async def _autocomplete(
        self,
        request: PlaceAutocompleteRequest,
    ) -> PlaceAutocompleteResult:
        payload = await self._fetch_json(
            method="POST",
            url=_AUTOCOMPLETE_URL,
            operation=ProviderOperation.AUTOCOMPLETE_PLACES,
            field_mask=_AUTOCOMPLETE_FIELD_MASK,
            body=_autocomplete_body(request),
        )
        retrieved_at = _require_utc(self._clock())
        try:
            response = _GoogleAutocompleteResponse.model_validate(payload)
            source = _source_metadata(
                retrieved_at,
                ttl_seconds=(
                    self._freshness_seconds
                    if response.suggestions
                    else self._negative_freshness_seconds
                ),
            )
            items: list[PlaceSuggestion] = []
            seen_ids: set[str] = set()
            for suggestion in response.suggestions:
                prediction = suggestion.place_prediction
                if prediction is None or prediction.place_id in seen_ids:
                    continue
                seen_ids.add(prediction.place_id)
                items.append(
                    PlaceSuggestion(
                        reference=_reference(prediction.place_id),
                        name_display=prediction.structured_format.main_text.text,
                        secondary_text=(
                            prediction.structured_format.secondary_text.text
                            if prediction.structured_format.secondary_text is not None
                            else None
                        ),
                        categories=_normalize_categories(prediction.types, allow_empty=True),
                        source=source,
                    )
                )
                if len(items) == request.limit:
                    break
            return PlaceAutocompleteResult(items=tuple(items), source=source)
        except (TypeError, ValueError, ValidationError):
            raise _provider_error(
                ProviderOperation.AUTOCOMPLETE_PLACES,
                ProviderErrorKind.INVALID_RESPONSE,
            ) from None

    async def _search(self, request: PlaceSearchRequest) -> PlaceSearchResult:
        if request.query is None:
            url = _NEARBY_SEARCH_URL
            body = _nearby_search_body(request)
        else:
            url = _TEXT_SEARCH_URL
            body = _text_search_body(request)
        payload = await self._fetch_json(
            method="POST",
            url=url,
            operation=ProviderOperation.SEARCH_PLACES,
            field_mask=_SEARCH_FIELD_MASK,
            body=body,
        )
        retrieved_at = _require_utc(self._clock())
        try:
            response = _GoogleSearchResponse.model_validate(payload)
            result_source = _source_metadata(
                retrieved_at,
                ttl_seconds=(
                    self._freshness_seconds if response.places else self._negative_freshness_seconds
                ),
            )
            items: list[PlaceSummary] = []
            seen_ids: set[str] = set()
            requested_categories = set(request.categories)
            for place in response.places:
                if place.id in seen_ids:
                    continue
                seen_ids.add(place.id)
                categories = _normalize_categories(place.types)
                if requested_categories and requested_categories.isdisjoint(categories):
                    continue
                items.append(
                    _normalize_summary(
                        place,
                        _source_metadata(
                            retrieved_at,
                            ttl_seconds=self._freshness_seconds,
                            source_url=place.google_maps_uri,
                            supplier_attributions=place.attributions,
                        ),
                        categories,
                    )
                )
                if len(items) == request.limit:
                    break
            if not items and response.places:
                result_source = _source_metadata(
                    retrieved_at,
                    ttl_seconds=self._negative_freshness_seconds,
                )
            return PlaceSearchResult(items=tuple(items), source=result_source)
        except (TypeError, ValueError, ValidationError):
            raise _provider_error(
                ProviderOperation.SEARCH_PLACES,
                ProviderErrorKind.INVALID_RESPONSE,
            ) from None

    async def _details(self, request: PlaceDetailsRequest) -> PlaceDetailsResult:
        operation = ProviderOperation.GET_PLACE_DETAILS
        url = f"{_GOOGLE_PLACES_ROOT}/places/{quote(request.reference.external_id, safe='')}"
        params = {"languageCode": request.locale}
        if request.autocomplete_session_id is not None:
            params["sessionToken"] = str(request.autocomplete_session_id)
        payload = await self._fetch_json(
            method="GET",
            url=url,
            operation=operation,
            field_mask=_DETAILS_FIELD_MASK,
            params=params,
            not_found_is_none=True,
        )
        retrieved_at = _require_utc(self._clock())
        if payload is None:
            return PlaceDetailsResult(
                status=PlaceDetailsStatus.NOT_FOUND,
                reference=request.reference,
                source=_source_metadata(
                    retrieved_at,
                    ttl_seconds=self._negative_freshness_seconds,
                ),
            )
        try:
            place = _GooglePlace.model_validate(payload)
            if place.id != request.reference.external_id:
                raise ValueError("details response reference does not match")
            source = _source_metadata(
                retrieved_at,
                ttl_seconds=self._freshness_seconds,
                source_url=place.google_maps_uri,
                supplier_attributions=place.attributions,
            )
            normalized = _normalize_details(place, source)
            return PlaceDetailsResult(
                status=PlaceDetailsStatus.FOUND,
                reference=request.reference,
                place=normalized,
                source=source,
            )
        except (TypeError, ValueError, ValidationError):
            raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE) from None

    async def _observe(
        self,
        operation: ProviderOperation,
        work: Callable[[], Awaitable[_T]],
    ) -> _T:
        started_at = time.monotonic()
        try:
            result = await work()
        except ProviderError as error:
            self._record_call(
                operation,
                ProviderCallOutcome(error.kind.value),
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise
        except Exception:
            self._record_call(
                operation,
                ProviderCallOutcome.INTERNAL_ERROR,
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise
        self._record_call(
            operation,
            ProviderCallOutcome.SUCCESS,
            duration_seconds=max(0.0, time.monotonic() - started_at),
        )
        return result

    async def _require_rate_limit_capacity(self, operation: ProviderOperation) -> None:
        try:
            decision = await self._rate_limiters[operation].acquire()
        except Exception:
            self._record_rate_limit(operation, ProviderRateLimitOutcome.ERROR)
            raise _provider_error(operation, ProviderErrorKind.UNAVAILABLE) from None
        if not decision.allowed:
            self._record_rate_limit(operation, ProviderRateLimitOutcome.REJECTED)
            raise _provider_error(
                operation,
                ProviderErrorKind.RATE_LIMITED,
                retry_after_seconds=decision.retry_after_seconds,
            )
        self._record_rate_limit(operation, ProviderRateLimitOutcome.ALLOWED)

    async def _fetch_json(
        self,
        *,
        method: str,
        url: str,
        operation: ProviderOperation,
        field_mask: str,
        body: dict[str, object] | None = None,
        params: dict[str, str] | None = None,
        not_found_is_none: bool = False,
    ) -> object | None:
        headers = {
            "Accept": "application/json",
            "X-Goog-Api-Key": self._api_key.get_secret_value(),
            "X-Goog-FieldMask": field_mask,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            with anyio.fail_after(self._timeout_seconds):
                async with self._http_client.stream(
                    method,
                    url,
                    headers=headers,
                    json=body,
                    params=params,
                    timeout=httpx.Timeout(self._timeout_seconds),
                ) as response:
                    if not_found_is_none and response.status_code == 404:
                        return None
                    if response.status_code >= 300:
                        raise _http_error(response, operation)
                    content_type = response.headers.get("content-type", "")
                    if not content_type.casefold().startswith("application/json"):
                        raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE)
                    raw_body = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw_body.extend(chunk)
                        if len(raw_body) > _MAX_RESPONSE_BYTES:
                            raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE)
        except ProviderError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise _provider_error(operation, ProviderErrorKind.TIMEOUT) from None
        except httpx.HTTPError:
            raise _provider_error(operation, ProviderErrorKind.UNAVAILABLE) from None

        try:
            payload: object = json.loads(bytes(raw_body))
            return payload
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            raise _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE) from None

    def _record_call(
        self,
        operation: ProviderOperation,
        outcome: ProviderCallOutcome,
        *,
        duration_seconds: float,
    ) -> None:
        try:
            self._telemetry.record_provider_call(
                service=ProviderService.PLACES,
                operation=operation,
                outcome=outcome,
                duration_seconds=duration_seconds,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    def _record_rate_limit(
        self,
        operation: ProviderOperation,
        outcome: ProviderRateLimitOutcome,
    ) -> None:
        try:
            self._telemetry.record_provider_rate_limit(
                service=ProviderService.PLACES,
                operation=operation,
                outcome=outcome,
            )
        except Exception as error:
            _log_telemetry_failure(error)


def _autocomplete_body(request: PlaceAutocompleteRequest) -> dict[str, object]:
    body: dict[str, object] = {
        "input": request.input_text,
        "languageCode": request.locale,
        "sessionToken": str(request.session_id),
    }
    if request.region_code is not None:
        body["regionCode"] = _google_cctld(request.region_code)
    if request.location_bias is not None:
        body["locationBias"] = _circle_payload(request.location_bias)
    return body


def _text_search_body(request: PlaceSearchRequest) -> dict[str, object]:
    if request.query is None:
        raise ValueError("text search requires a query")
    body: dict[str, object] = {
        "textQuery": request.query,
        "languageCode": request.locale,
        "pageSize": 20 if request.categories else request.limit,
    }
    if request.region_code is not None:
        body["regionCode"] = request.region_code
    if request.location_bias is not None:
        body["locationBias"] = _circle_payload(request.location_bias)
    return body


def _nearby_search_body(request: PlaceSearchRequest) -> dict[str, object]:
    if request.query is not None or request.location_bias is None:
        raise ValueError("nearby search requires categories and a location")
    body: dict[str, object] = {
        "languageCode": request.locale,
        "locationRestriction": _circle_payload(request.location_bias),
        "maxResultCount": request.limit,
    }
    if request.region_code is not None:
        body["regionCode"] = request.region_code
    filter_types = _filter_types(request.categories)
    if filter_types:
        body["includedTypes"] = list(filter_types)
    return body


def _circle_payload(circle: GeoCircle) -> dict[str, object]:
    return {
        "circle": {
            "center": {
                "latitude": circle.center.latitude,
                "longitude": circle.center.longitude,
            },
            "radius": float(circle.radius_meters),
        }
    }


def _reference(external_id: str) -> ProviderReference:
    return ProviderReference(provider_id=GOOGLE_MAPS_PROVIDER_ID, external_id=external_id)


def _normalize_summary(
    place: _GooglePlace,
    source: SourceMetadata,
    categories: tuple[PlaceCategory, ...],
) -> PlaceSummary:
    return PlaceSummary(
        reference=_reference(place.id),
        name_display=place.display_name.text,
        formatted_address=place.formatted_address,
        location=GeoPoint(
            latitude=place.location.latitude,
            longitude=place.location.longitude,
        ),
        categories=categories,
        source=source,
    )


def _normalize_details(place: _GooglePlace, source: SourceMetadata) -> PlaceDetails:
    summary = _normalize_summary(place, source, _normalize_categories(place.types))
    return PlaceDetails(
        **summary.model_dump(),
        timezone=place.time_zone.id if place.time_zone is not None else None,
        regular_opening_hours=_normalize_opening_hours(place.regular_opening_hours),
        price_level=_normalize_price_level(place.price_level),
        rating=Decimal(str(place.rating)) if place.rating is not None else None,
        review_count=place.user_rating_count,
        website_url=place.website_uri,
        phone_number=place.international_phone_number or place.national_phone_number,
    )


def _normalize_opening_hours(
    opening_hours: _GoogleOpeningHours | None,
) -> tuple[OpeningPeriod, ...] | None:
    if opening_hours is None:
        return None
    if not opening_hours.periods:
        return ()
    if len(opening_hours.periods) == 1 and _is_always_open(opening_hours.periods[0]):
        return tuple(
            OpeningPeriod(
                opens_day=day,
                opens_at=local_time(0, 0),
                closes_day=(day + 1) % 7,
                closes_at=local_time(0, 0),
            )
            for day in range(7)
        )
    normalized: list[OpeningPeriod] = []
    seen: set[tuple[int, int, int, int, int, int]] = set()
    for period in opening_hours.periods:
        if period.close is None:
            raise ValueError("only the canonical always-open period may omit close")
        key = (
            period.open.day,
            period.open.hour,
            period.open.minute,
            period.close.day,
            period.close.hour,
            period.close.minute,
        )
        if key in seen:
            continue
        seen.add(key)
        normalized.append(
            OpeningPeriod(
                opens_day=_monday_based_day(period.open.day),
                opens_at=local_time(period.open.hour, period.open.minute),
                closes_day=_monday_based_day(period.close.day),
                closes_at=local_time(period.close.hour, period.close.minute),
            )
        )
    return tuple(normalized)


def _is_always_open(period: _GoogleOpeningPeriod) -> bool:
    return (
        period.close is None
        and period.open.day == 0
        and period.open.hour == 0
        and period.open.minute == 0
    )


def _monday_based_day(google_day: int) -> int:
    return (google_day + 6) % 7


def _normalize_price_level(value: str | None) -> PriceLevel | None:
    if value is None or value == "PRICE_LEVEL_UNSPECIFIED":
        return None
    mapping = {
        "PRICE_LEVEL_FREE": PriceLevel.FREE,
        "PRICE_LEVEL_INEXPENSIVE": PriceLevel.INEXPENSIVE,
        "PRICE_LEVEL_MODERATE": PriceLevel.MODERATE,
        "PRICE_LEVEL_EXPENSIVE": PriceLevel.EXPENSIVE,
        "PRICE_LEVEL_VERY_EXPENSIVE": PriceLevel.VERY_EXPENSIVE,
    }
    try:
        return mapping[value]
    except KeyError:
        raise ValueError("unknown supplier price level") from None


_CATEGORY_BY_TYPE: dict[str, PlaceCategory] = {
    "amusement_park": PlaceCategory.ATTRACTION,
    "aquarium": PlaceCategory.ATTRACTION,
    "historical_landmark": PlaceCategory.ATTRACTION,
    "landmark": PlaceCategory.ATTRACTION,
    "observation_deck": PlaceCategory.ATTRACTION,
    "tourist_attraction": PlaceCategory.ATTRACTION,
    "zoo": PlaceCategory.ATTRACTION,
    "art_gallery": PlaceCategory.CULTURE,
    "art_museum": PlaceCategory.CULTURE,
    "buddhist_temple": PlaceCategory.CULTURE,
    "castle": PlaceCategory.CULTURE,
    "cultural_landmark": PlaceCategory.CULTURE,
    "cultural_center": PlaceCategory.CULTURE,
    "historical_place": PlaceCategory.CULTURE,
    "history_museum": PlaceCategory.CULTURE,
    "library": PlaceCategory.CULTURE,
    "monument": PlaceCategory.CULTURE,
    "museum": PlaceCategory.CULTURE,
    "performing_arts_theater": PlaceCategory.CULTURE,
    "shinto_shrine": PlaceCategory.CULTURE,
    "beach": PlaceCategory.NATURE,
    "botanical_garden": PlaceCategory.NATURE,
    "hiking_area": PlaceCategory.NATURE,
    "national_park": PlaceCategory.NATURE,
    "nature_preserve": PlaceCategory.NATURE,
    "park": PlaceCategory.NATURE,
    "scenic_spot": PlaceCategory.NATURE,
    "bakery": PlaceCategory.FOOD,
    "bar": PlaceCategory.FOOD,
    "cafe": PlaceCategory.FOOD,
    "food": PlaceCategory.FOOD,
    "restaurant": PlaceCategory.FOOD,
    "market": PlaceCategory.SHOPPING,
    "shopping_mall": PlaceCategory.SHOPPING,
    "store": PlaceCategory.SHOPPING,
    "bed_and_breakfast": PlaceCategory.LODGING,
    "guest_house": PlaceCategory.LODGING,
    "hostel": PlaceCategory.LODGING,
    "hotel": PlaceCategory.LODGING,
    "lodging": PlaceCategory.LODGING,
    "resort_hotel": PlaceCategory.LODGING,
    "airport": PlaceCategory.TRANSPORT,
    "bus_station": PlaceCategory.TRANSPORT,
    "ferry_terminal": PlaceCategory.TRANSPORT,
    "subway_station": PlaceCategory.TRANSPORT,
    "train_station": PlaceCategory.TRANSPORT,
    "transit_station": PlaceCategory.TRANSPORT,
    "bowling_alley": PlaceCategory.ENTERTAINMENT,
    "casino": PlaceCategory.ENTERTAINMENT,
    "movie_theater": PlaceCategory.ENTERTAINMENT,
    "night_club": PlaceCategory.ENTERTAINMENT,
    "stadium": PlaceCategory.ENTERTAINMENT,
}

_FILTER_TYPES_BY_CATEGORY: dict[PlaceCategory, tuple[str, ...]] = {
    PlaceCategory.ATTRACTION: (
        "amusement_park",
        "aquarium",
        "historical_landmark",
        "observation_deck",
        "tourist_attraction",
        "zoo",
    ),
    PlaceCategory.CULTURE: (
        "art_gallery",
        "art_museum",
        "buddhist_temple",
        "castle",
        "cultural_landmark",
        "cultural_center",
        "historical_place",
        "history_museum",
        "library",
        "monument",
        "museum",
        "performing_arts_theater",
        "shinto_shrine",
    ),
    PlaceCategory.NATURE: (
        "beach",
        "botanical_garden",
        "hiking_area",
        "national_park",
        "nature_preserve",
        "park",
        "scenic_spot",
    ),
    PlaceCategory.FOOD: ("bakery", "bar", "cafe", "restaurant"),
    PlaceCategory.SHOPPING: ("market", "shopping_mall", "store"),
    PlaceCategory.LODGING: (
        "bed_and_breakfast",
        "guest_house",
        "hostel",
        "hotel",
        "resort_hotel",
    ),
    PlaceCategory.TRANSPORT: (
        "airport",
        "bus_station",
        "ferry_terminal",
        "subway_station",
        "train_station",
        "transit_station",
    ),
    PlaceCategory.ENTERTAINMENT: (
        "bowling_alley",
        "casino",
        "movie_theater",
        "night_club",
        "stadium",
    ),
    PlaceCategory.OTHER: (),
}


def _normalize_categories(
    values: list[str],
    *,
    allow_empty: bool = False,
) -> tuple[PlaceCategory, ...]:
    categories: list[PlaceCategory] = []
    seen: set[PlaceCategory] = set()
    for value in values:
        category = _CATEGORY_BY_TYPE.get(value)
        if category is None or category in seen:
            continue
        seen.add(category)
        categories.append(category)
    if not categories and not allow_empty:
        return (PlaceCategory.OTHER,)
    return tuple(categories)


def _filter_types(categories: tuple[PlaceCategory, ...]) -> tuple[str, ...]:
    if PlaceCategory.OTHER in categories:
        return ()
    values: list[str] = []
    seen: set[str] = set()
    for category in categories:
        for value in _FILTER_TYPES_BY_CATEGORY[category]:
            if value not in seen:
                seen.add(value)
                values.append(value)
    if len(values) > 50:
        raise RuntimeError("code-owned Places filters exceed supplier limit")
    return tuple(values)


def _source_metadata(
    retrieved_at: datetime,
    *,
    ttl_seconds: int,
    source_url: HttpUrl | None = None,
    supplier_attributions: list[_GoogleAttribution] | None = None,
) -> SourceMetadata:
    attributions: list[Attribution] = [GOOGLE_MAPS_ATTRIBUTION]
    seen = {(GOOGLE_MAPS_ATTRIBUTION.text, str(GOOGLE_MAPS_ATTRIBUTION.url))}
    for item in supplier_attributions or []:
        attribution = Attribution(text=item.provider, url=item.provider_uri)
        key = (attribution.text, str(attribution.url))
        if key in seen:
            continue
        seen.add(key)
        attributions.append(attribution)
    return SourceMetadata(
        provider_id=GOOGLE_MAPS_PROVIDER_ID,
        retrieved_at=retrieved_at,
        expires_at=retrieved_at + timedelta(seconds=ttl_seconds),
        source_url=source_url,
        attributions=tuple(attributions),
    )


def _google_cctld(region_code: str) -> str:
    return "uk" if region_code == "GB" else region_code.casefold()


def _http_error(response: httpx.Response, operation: ProviderOperation) -> ProviderError:
    status_code = response.status_code
    if status_code == 401:
        return _provider_error(operation, ProviderErrorKind.AUTHENTICATION)
    if status_code == 403:
        return _provider_error(operation, ProviderErrorKind.PERMISSION_DENIED)
    if status_code == 429:
        return _provider_error(
            operation,
            ProviderErrorKind.RATE_LIMITED,
            retry_after_seconds=_retry_after_seconds(response.headers.get("retry-after")),
        )
    if 400 <= status_code < 500:
        return _provider_error(operation, ProviderErrorKind.INVALID_REQUEST)
    if status_code >= 500:
        return _provider_error(operation, ProviderErrorKind.UNAVAILABLE)
    return _provider_error(operation, ProviderErrorKind.INVALID_RESPONSE)


def _retry_after_seconds(raw_value: str | None) -> int | None:
    if raw_value is None or not raw_value.isascii() or not raw_value.isdigit():
        return None
    value = int(raw_value)
    return value if 1 <= value <= 86_400 else None


def _provider_error(
    operation: ProviderOperation,
    kind: ProviderErrorKind,
    *,
    retry_after_seconds: int | None = None,
) -> ProviderError:
    return ProviderError(
        service=ProviderService.PLACES,
        operation=operation.value,
        kind=kind,
        retry_after_seconds=retry_after_seconds,
    )


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise RuntimeError("places clock must return UTC")
    return value


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _log_telemetry_failure(error: Exception) -> None:
    logger.warning(
        "provider telemetry failed",
        extra={
            "error_code": "provider_telemetry_unavailable",
            "error_type": type(error).__name__,
        },
    )


__all__ = ["GooglePlacesAdapter"]
