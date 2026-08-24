"""Google Geocoding API v3 adapter behind provider-neutral contracts."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Annotated, Literal

import anyio
import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from travel_planner.providers.contracts import (
    GeoCircle,
    GeocodeCandidate,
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
)
from travel_planner.providers.google_maps import (
    GOOGLE_MAPS_ATTRIBUTION,
    GOOGLE_MAPS_PROVIDER_ID,
)
from travel_planner.providers.telemetry import (
    NOOP_PROVIDER_TELEMETRY,
    ProviderCacheOutcome,
    ProviderCallOutcome,
    ProviderOperation,
    ProviderRateLimitOutcome,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from travel_planner.providers.geocoding.cache import GeocodingCache
    from travel_planner.providers.geocoding.rate_limit import GeocodingRateLimiter
    from travel_planner.providers.telemetry import ProviderTelemetry

logger = logging.getLogger(__name__)

_GOOGLE_GEOCODING_URL = "https://maps.googleapis.com/maps/api/geocode/json"
_MAX_RESPONSE_BYTES = 512 * 1024
_EARTH_RADIUS_METERS = 6_371_008.8
_NO_RESULT_FRESHNESS_SECONDS = 60
_CACHE_KEY_DOMAIN = b"ai-travel-planner:geocoding-cache:v1\x00"


class _GoogleModel(BaseModel):
    """Strict bounded schema for the supplier response only."""

    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
    )


class _GoogleAddressComponent(_GoogleModel):
    long_name: Annotated[str, Field(min_length=1, max_length=500)]
    short_name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    types: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=100)]], Field(max_length=20)
    ]


class _GoogleLocation(_GoogleModel):
    lat: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    lng: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


class _GoogleGeometry(_GoogleModel):
    location: _GoogleLocation
    location_type: Literal[
        "ROOFTOP",
        "RANGE_INTERPOLATED",
        "GEOMETRIC_CENTER",
        "APPROXIMATE",
    ]


class _GoogleGeocodeItem(_GoogleModel):
    address_components: Annotated[list[_GoogleAddressComponent], Field(max_length=100)]
    formatted_address: Annotated[str, Field(min_length=1, max_length=1_000)]
    geometry: _GoogleGeometry
    place_id: Annotated[str, Field(min_length=1, max_length=512)]
    types: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=100)]], Field(max_length=30)
    ]
    partial_match: bool = False


class _GoogleGeocodingResponse(_GoogleModel):
    status: Annotated[str, Field(min_length=1, max_length=32)]
    results: Annotated[list[_GoogleGeocodeItem], Field(max_length=100)] = []


class GoogleGeocodingAdapter:
    """Resolve destinations through a bounded Google HTTP and Redis boundary."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        http_client: httpx.AsyncClient,
        cache: GeocodingCache,
        rate_limiter: GeocodingRateLimiter,
        timeout_seconds: float,
        cache_ttl_seconds: int,
        clock: Callable[[], datetime] | None = None,
        telemetry: ProviderTelemetry | None = None,
    ) -> None:
        raw_api_key = api_key.get_secret_value()
        if not 20 <= len(raw_api_key) <= 255 or any(
            ord(character) < 33 for character in raw_api_key
        ):
            raise ValueError("Google Maps API key has an invalid format")
        if isinstance(timeout_seconds, bool) or not 0 < timeout_seconds <= 10:
            raise ValueError("geocoding timeout must be between 0 and 10 seconds")
        if isinstance(cache_ttl_seconds, bool) or not 30 <= cache_ttl_seconds <= 2_592_000:
            raise ValueError("geocoding cache TTL must be between 30 and 2592000")
        self._api_key = api_key
        self._http_client = http_client
        self._cache = cache
        self._rate_limiter = rate_limiter
        self._timeout_seconds = timeout_seconds
        self._cache_ttl_seconds = cache_ttl_seconds
        self._clock = clock if clock is not None else _utc_now
        self._telemetry = telemetry if telemetry is not None else NOOP_PROVIDER_TELEMETRY

    async def geocode(self, request: GeocodeRequest) -> GeocodeResult:
        """Resolve one query without silently selecting an ambiguous candidate."""
        cache_digest = _cache_digest(request, self._api_key)
        if request.accept_coordinates_only:
            cached_result = await self._read_cache(cache_digest, request)
            if cached_result is not None:
                return cached_result
        else:
            self._record_cache(ProviderCacheOutcome.BYPASSED)

        await self._require_rate_limit_capacity()
        result = await self._resolve_observed(request)
        await self._write_cache(cache_digest, result)
        return result

    async def _read_cache(
        self,
        cache_digest: str,
        request: GeocodeRequest,
    ) -> GeocodeResult | None:
        try:
            entry = await self._cache.get(cache_digest)
        except Exception as error:
            self._record_cache(ProviderCacheOutcome.ERROR)
            logger.warning(
                "geocoding cache read failed",
                extra={
                    "error_code": "provider_cache_unavailable",
                    "error_type": type(error).__name__,
                },
            )
            return None
        if entry is None:
            self._record_cache(ProviderCacheOutcome.MISS)
            return None
        now = _require_utc(self._clock())
        if entry.source.provider_id != GOOGLE_MAPS_PROVIDER_ID or entry.source.expires_at <= now:
            self._record_cache(ProviderCacheOutcome.STALE)
            await self._delete_cache_entry(cache_digest)
            return None
        self._record_cache(ProviderCacheOutcome.HIT)
        return _result_from_cache(entry, request)

    async def _delete_cache_entry(self, cache_digest: str) -> None:
        try:
            await self._cache.delete(cache_digest)
        except Exception as error:
            logger.warning(
                "geocoding cache delete failed",
                extra={
                    "error_code": "provider_cache_unavailable",
                    "error_type": type(error).__name__,
                },
            )

    async def _write_cache(self, cache_digest: str, result: GeocodeResult) -> None:
        entry = _cache_entry_from_result(result)
        if entry is None:
            self._record_cache(ProviderCacheOutcome.WRITE_SKIPPED)
            return
        try:
            await self._cache.set(
                cache_digest,
                entry,
                ttl_seconds=self._cache_ttl_seconds,
            )
            self._record_cache(ProviderCacheOutcome.WRITE_SUCCESS)
        except Exception as error:
            self._record_cache(ProviderCacheOutcome.ERROR)
            logger.warning(
                "geocoding cache write failed",
                extra={
                    "error_code": "provider_cache_unavailable",
                    "error_type": type(error).__name__,
                },
            )

    async def _require_rate_limit_capacity(self) -> None:
        try:
            decision = await self._rate_limiter.acquire()
        except Exception:
            self._record_rate_limit(ProviderRateLimitOutcome.ERROR)
            raise ProviderError(
                service=ProviderService.GEOCODING,
                operation="geocode",
                kind=ProviderErrorKind.UNAVAILABLE,
            ) from None
        if not decision.allowed:
            self._record_rate_limit(ProviderRateLimitOutcome.REJECTED)
            raise ProviderError(
                service=ProviderService.GEOCODING,
                operation="geocode",
                kind=ProviderErrorKind.RATE_LIMITED,
                retry_after_seconds=decision.retry_after_seconds,
            )
        self._record_rate_limit(ProviderRateLimitOutcome.ALLOWED)

    async def _resolve_observed(
        self,
        request: GeocodeRequest,
    ) -> GeocodeResult:
        started_at = time.monotonic()
        try:
            response = await self._fetch(request)
            retrieved_at = _require_utc(self._clock())
            result = self._normalize_response(response, request, retrieved_at)
        except ProviderError as error:
            self._record_call(
                ProviderCallOutcome(error.kind.value),
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise
        except Exception:
            self._record_call(
                ProviderCallOutcome.INTERNAL_ERROR,
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise
        self._record_call(
            ProviderCallOutcome.SUCCESS,
            duration_seconds=max(0.0, time.monotonic() - started_at),
        )
        return result

    def _record_call(
        self,
        outcome: ProviderCallOutcome,
        *,
        duration_seconds: float,
    ) -> None:
        try:
            self._telemetry.record_provider_call(
                service=ProviderService.GEOCODING,
                operation=ProviderOperation.GEOCODE,
                outcome=outcome,
                duration_seconds=duration_seconds,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    def _record_cache(self, outcome: ProviderCacheOutcome) -> None:
        try:
            self._telemetry.record_provider_cache(
                service=ProviderService.GEOCODING,
                operation=ProviderOperation.GEOCODE,
                outcome=outcome,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    def _record_rate_limit(self, outcome: ProviderRateLimitOutcome) -> None:
        try:
            self._telemetry.record_provider_rate_limit(
                service=ProviderService.GEOCODING,
                operation=ProviderOperation.GEOCODE,
                outcome=outcome,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    async def _fetch(self, request: GeocodeRequest) -> _GoogleGeocodingResponse:
        params = _request_parameters(request, self._api_key)
        try:
            with anyio.fail_after(self._timeout_seconds):
                async with self._http_client.stream(
                    "GET",
                    _GOOGLE_GEOCODING_URL,
                    params=params,
                    headers={"Accept": "application/json"},
                    timeout=httpx.Timeout(self._timeout_seconds),
                ) as response:
                    if response.status_code >= 300:
                        raise _http_error(response)
                    content_type = response.headers.get("content-type", "")
                    if not content_type.casefold().startswith("application/json"):
                        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > _MAX_RESPONSE_BYTES:
                            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        except ProviderError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise _provider_error(ProviderErrorKind.TIMEOUT) from None
        except httpx.HTTPError:
            raise _provider_error(ProviderErrorKind.UNAVAILABLE) from None

        try:
            payload: object = json.loads(bytes(body))
            return _GoogleGeocodingResponse.model_validate(payload)
        except (json.JSONDecodeError, UnicodeDecodeError, ValidationError, ValueError):
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE) from None

    def _normalize_response(
        self,
        response: _GoogleGeocodingResponse,
        request: GeocodeRequest,
        retrieved_at: datetime,
    ) -> GeocodeResult:
        if response.status == "ZERO_RESULTS":
            if response.results:
                raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
            return GeocodeResult(
                status=GeocodeStatus.NO_RESULT,
                source=_source_metadata(
                    retrieved_at,
                    ttl_seconds=_NO_RESULT_FRESHNESS_SECONDS,
                ),
            )
        if response.status != "OK":
            raise _google_status_error(response.status)
        if not response.results:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)

        source = _source_metadata(retrieved_at, ttl_seconds=self._cache_ttl_seconds)
        candidates: list[GeocodeCandidate] = []
        seen_references: set[str] = set()
        try:
            for item in response.results:
                if item.place_id in seen_references:
                    continue
                seen_references.add(item.place_id)
                candidates.append(_normalize_candidate(item, source))
                if len(candidates) == request.max_results:
                    break
        except (TypeError, ValueError, ValidationError):
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE) from None
        if not candidates:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)

        status = GeocodeStatus.MATCHED if len(candidates) == 1 else GeocodeStatus.AMBIGUOUS
        return GeocodeResult(
            status=status,
            candidates=tuple(candidates),
            source=source,
        )


def _cache_digest(request: GeocodeRequest, api_key: SecretStr) -> str:
    canonical_request = json.dumps(
        request.model_dump(mode="json", exclude={"accept_coordinates_only"}),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hmac.new(
        api_key.get_secret_value().encode("utf-8"),
        _CACHE_KEY_DOMAIN + canonical_request,
        hashlib.sha256,
    ).hexdigest()


def _request_parameters(request: GeocodeRequest, api_key: SecretStr) -> dict[str, str]:
    params = {
        "address": request.query,
        "key": api_key.get_secret_value(),
        "language": request.locale,
    }
    if request.region_code is not None:
        params["region"] = _google_region_code(request.region_code)
    if request.location_bias is not None:
        params["bounds"] = _circle_bounds(request.location_bias)
    return params


def _google_region_code(region_code: str) -> str:
    """Translate the only ISO/ccTLD mismatch relevant to Google's region bias."""
    return "uk" if region_code == "GB" else region_code.casefold()


def _circle_bounds(circle: GeoCircle) -> str:
    latitude = circle.center.latitude
    longitude = circle.center.longitude
    angular_radius = circle.radius_meters / _EARTH_RADIUS_METERS
    latitude_delta = math.degrees(angular_radius)
    latitude_radians = math.radians(latitude)
    south = max(-90.0, latitude - latitude_delta)
    north = min(90.0, latitude + latitude_delta)
    if south == -90.0 or north == 90.0 or abs(math.cos(latitude_radians)) < 1e-12:
        longitude_delta = 180.0
    else:
        longitude_delta = min(
            180.0,
            math.degrees(angular_radius / abs(math.cos(latitude_radians))),
        )
    west = _wrap_longitude(longitude - longitude_delta)
    east = _wrap_longitude(longitude + longitude_delta)
    return f"{south:.7f},{west:.7f}|{north:.7f},{east:.7f}"


def _wrap_longitude(value: float) -> float:
    wrapped = (value + 180.0) % 360.0 - 180.0
    return 180.0 if wrapped == -180.0 and value > 0 else wrapped


def _normalize_candidate(
    item: _GoogleGeocodeItem,
    source: SourceMetadata,
) -> GeocodeCandidate:
    granularity = _granularity(item.types)
    return GeocodeCandidate(
        reference=ProviderReference(
            provider_id=GOOGLE_MAPS_PROVIDER_ID,
            external_id=item.place_id,
        ),
        name_display=_candidate_name(item, granularity),
        formatted_address=item.formatted_address,
        location=GeoPoint(
            latitude=item.geometry.location.lat,
            longitude=item.geometry.location.lng,
        ),
        granularity=granularity,
        country_code=_country_code(item.address_components),
        administrative_area=_component_long_name(
            item.address_components,
            "administrative_area_level_1",
            "administrative_area_level_2",
        ),
        locality=_component_long_name(
            item.address_components,
            "locality",
            "postal_town",
            "sublocality_level_1",
            "sublocality",
        ),
        partial_match=item.partial_match,
        source=source,
    )


def _granularity(types: list[str]) -> GeocodeGranularity:
    type_set = set(types)
    if type_set & {"point_of_interest", "establishment"}:
        return GeocodeGranularity.POINT_OF_INTEREST
    if type_set & {"street_address", "premise", "subpremise"}:
        return GeocodeGranularity.ADDRESS
    if type_set & {"route", "intersection"}:
        return GeocodeGranularity.STREET
    if type_set & {
        "sublocality",
        "sublocality_level_1",
        "sublocality_level_2",
        "neighborhood",
    }:
        return GeocodeGranularity.DISTRICT
    if type_set & {"locality", "postal_town"}:
        return GeocodeGranularity.CITY
    if any(value.startswith("administrative_area_level_") for value in type_set):
        return GeocodeGranularity.REGION
    if "country" in type_set:
        return GeocodeGranularity.COUNTRY
    return GeocodeGranularity.UNKNOWN


def _candidate_name(
    item: _GoogleGeocodeItem,
    granularity: GeocodeGranularity,
) -> str:
    desired_types: dict[GeocodeGranularity, tuple[str, ...]] = {
        GeocodeGranularity.POINT_OF_INTEREST: ("point_of_interest", "premise"),
        GeocodeGranularity.ADDRESS: ("premise", "subpremise"),
        GeocodeGranularity.STREET: ("route",),
        GeocodeGranularity.DISTRICT: (
            "sublocality_level_1",
            "sublocality",
            "neighborhood",
        ),
        GeocodeGranularity.CITY: ("locality", "postal_town"),
        GeocodeGranularity.REGION: (
            "administrative_area_level_1",
            "administrative_area_level_2",
        ),
        GeocodeGranularity.COUNTRY: ("country",),
        GeocodeGranularity.UNKNOWN: (),
    }
    component_name = _component_long_name(
        item.address_components,
        *desired_types[granularity],
    )
    return component_name if component_name is not None else item.formatted_address


def _component_long_name(
    components: list[_GoogleAddressComponent],
    *desired_types: str,
) -> str | None:
    for desired_type in desired_types:
        for component in components:
            if desired_type in component.types:
                return component.long_name
    return None


def _country_code(components: list[_GoogleAddressComponent]) -> str | None:
    for component in components:
        if "country" not in component.types or component.short_name is None:
            continue
        country_code = component.short_name.upper()
        return country_code if len(country_code) == 2 and country_code.isalpha() else None
    return None


def _source_metadata(retrieved_at: datetime, *, ttl_seconds: int) -> SourceMetadata:
    return SourceMetadata(
        provider_id=GOOGLE_MAPS_PROVIDER_ID,
        retrieved_at=retrieved_at,
        expires_at=retrieved_at + timedelta(seconds=ttl_seconds),
        attributions=(GOOGLE_MAPS_ATTRIBUTION,),
    )


def _cache_entry_from_result(result: GeocodeResult) -> GeocodingCacheEntry | None:
    if result.status is not GeocodeStatus.MATCHED or result.candidates[0].partial_match:
        return None
    return GeocodingCacheEntry(
        status=result.status,
        candidates=tuple(
            CachedGeocodeCandidate(
                reference=candidate.reference,
                location=candidate.location,
            )
            for candidate in result.candidates
        ),
        source=result.source,
    )


def _result_from_cache(
    entry: GeocodingCacheEntry,
    request: GeocodeRequest,
) -> GeocodeResult:
    return GeocodeResult(
        status=entry.status,
        candidates=tuple(
            GeocodeCandidate(
                reference=candidate.reference,
                name_display=request.query,
                formatted_address=None,
                location=candidate.location,
                granularity=GeocodeGranularity.UNKNOWN,
                content_level=GeocodeContentLevel.COORDINATES_ONLY,
                text_origin=GeocodeTextOrigin.USER_INPUT,
                source=entry.source,
            )
            for candidate in entry.candidates
        ),
        source=entry.source,
    )


def _google_status_error(status: str) -> ProviderError:
    status_kinds = {
        "OVER_QUERY_LIMIT": ProviderErrorKind.RATE_LIMITED,
        "OVER_DAILY_LIMIT": ProviderErrorKind.QUOTA_EXHAUSTED,
        "REQUEST_DENIED": ProviderErrorKind.PERMISSION_DENIED,
        "INVALID_REQUEST": ProviderErrorKind.INVALID_REQUEST,
        "UNKNOWN_ERROR": ProviderErrorKind.UNAVAILABLE,
    }
    return _provider_error(status_kinds.get(status, ProviderErrorKind.INVALID_RESPONSE))


def _http_error(response: httpx.Response) -> ProviderError:
    status_code = response.status_code
    if status_code == 401:
        return _provider_error(ProviderErrorKind.AUTHENTICATION)
    if status_code == 403:
        return _provider_error(ProviderErrorKind.PERMISSION_DENIED)
    if status_code == 429:
        return _provider_error(
            ProviderErrorKind.RATE_LIMITED,
            retry_after_seconds=_retry_after_seconds(response.headers.get("retry-after")),
        )
    if 400 <= status_code < 500:
        return _provider_error(ProviderErrorKind.INVALID_REQUEST)
    if status_code >= 500:
        return _provider_error(ProviderErrorKind.UNAVAILABLE)
    return _provider_error(ProviderErrorKind.INVALID_RESPONSE)


def _retry_after_seconds(raw_value: str | None) -> int | None:
    if raw_value is None or not raw_value.isascii() or not raw_value.isdigit():
        return None
    value = int(raw_value)
    return value if 1 <= value <= 86_400 else None


def _provider_error(
    kind: ProviderErrorKind,
    *,
    retry_after_seconds: int | None = None,
) -> ProviderError:
    return ProviderError(
        service=ProviderService.GEOCODING,
        operation="geocode",
        kind=kind,
        retry_after_seconds=retry_after_seconds,
    )


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise RuntimeError("geocoding clock must return UTC")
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
