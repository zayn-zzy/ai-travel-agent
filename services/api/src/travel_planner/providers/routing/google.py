"""Google Routes Compute Route Matrix adapter behind neutral contracts."""

from __future__ import annotations

import json
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import TYPE_CHECKING, Annotated, Literal

import anyio
import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, TypeAdapter, ValidationError

from travel_planner.providers.contracts import (
    ProviderError,
    ProviderErrorKind,
    ProviderService,
    RouteElementStatus,
    RouteMatrixElement,
    RouteMatrixRequest,
    RouteMatrixResult,
    RouteNotice,
    RouteWaypoint,
    RoutingCapabilities,
    SourceMetadata,
    TravelMode,
)
from travel_planner.providers.contracts.routing import MAX_MATRIX_ELEMENTS, MAX_MATRIX_LOCATIONS
from travel_planner.providers.google_maps import GOOGLE_MAPS_ATTRIBUTION, GOOGLE_MAPS_PROVIDER_ID
from travel_planner.providers.telemetry import (
    NOOP_PROVIDER_TELEMETRY,
    ProviderCallOutcome,
    ProviderOperation,
    ProviderRateLimitOutcome,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from travel_planner.providers.rate_limit import WeightedProviderRateLimiter
    from travel_planner.providers.telemetry import ProviderTelemetry

logger = logging.getLogger(__name__)

_ROUTE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
_ROUTES_SOURCE_URL = HttpUrl("https://developers.google.com/maps/documentation/routes")
_FIELD_MASK = "originIndex,destinationIndex,status,condition,distanceMeters,duration"
_MAX_RESPONSE_BYTES = 1024 * 1024
_DURATION_PATTERN = re.compile(r"^(0|[1-9][0-9]*)(?:\.([0-9]{1,9}))?s$")
_OPERATION = ProviderOperation.COMPUTE_ROUTE_MATRIX


class _GoogleModel(BaseModel):
    """Strict supplier-only response schema."""

    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
        strict=True,
        populate_by_name=True,
    )


class _GoogleStatus(_GoogleModel):
    code: Annotated[int, Field(strict=True, ge=0)] = 0


class _GoogleMatrixElement(_GoogleModel):
    origin_index: Annotated[int, Field(alias="originIndex", strict=True, ge=0)]
    destination_index: Annotated[int, Field(alias="destinationIndex", strict=True, ge=0)]
    status: _GoogleStatus = _GoogleStatus()
    condition: Literal["ROUTE_EXISTS", "ROUTE_NOT_FOUND"] | None = None
    distance_meters: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        default=None,
        alias="distanceMeters",
    )
    duration: Annotated[str, Field(min_length=2, max_length=64)] | None = None


_GOOGLE_ELEMENTS = TypeAdapter(list[_GoogleMatrixElement])


@dataclass(frozen=True, slots=True)
class _NormalizedElement:
    status: RouteElementStatus
    distance_meters: int | None = None
    duration_seconds: int | None = None


@dataclass(frozen=True, slots=True)
class _Tile:
    origin_start: int
    origin_end: int
    destination_start: int
    destination_end: int

    @property
    def element_count(self) -> int:
        return (self.origin_end - self.origin_start) * (
            self.destination_end - self.destination_start
        )


class GoogleRoutingAdapter:
    """Compute a complete matrix with request-scoped coordinate deduplication."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        http_client: httpx.AsyncClient,
        rate_limiter: WeightedProviderRateLimiter,
        timeout_seconds: float,
        result_freshness_seconds: int,
        max_elements_per_http_call: int = 100,
        max_elements_per_request: int = MAX_MATRIX_ELEMENTS,
        clock: Callable[[], datetime] | None = None,
        telemetry: ProviderTelemetry | None = None,
    ) -> None:
        raw_key = api_key.get_secret_value()
        if not 20 <= len(raw_key) <= 255 or any(ord(character) < 33 for character in raw_key):
            raise ValueError("Google Maps API key has an invalid format")
        if isinstance(timeout_seconds, bool) or not 0 < timeout_seconds <= 15:
            raise ValueError("routing timeout must be between 0 and 15 seconds")
        if (
            isinstance(result_freshness_seconds, bool)
            or not 30 <= result_freshness_seconds <= 3_600
        ):
            raise ValueError("routing freshness must be between 30 and 3600 seconds")
        if (
            isinstance(max_elements_per_http_call, bool)
            or not 1 <= max_elements_per_http_call <= MAX_MATRIX_ELEMENTS
        ):
            raise ValueError("routing batch size must be between 1 and 100 elements")
        if (
            isinstance(max_elements_per_request, bool)
            or not max_elements_per_http_call <= max_elements_per_request <= MAX_MATRIX_ELEMENTS
        ):
            raise ValueError("routing request capacity must cover one batch and be at most 100")
        self._api_key = api_key
        self._http_client = http_client
        self._rate_limiter = rate_limiter
        self._timeout_seconds = timeout_seconds
        self._result_freshness_seconds = result_freshness_seconds
        self._max_elements_per_http_call = max_elements_per_http_call
        self._max_elements_per_request = max_elements_per_request
        self._clock = clock if clock is not None else _utc_now
        self._telemetry = telemetry if telemetry is not None else NOOP_PROVIDER_TELEMETRY

    async def get_capabilities(self) -> RoutingCapabilities:
        """Return the stable application guardrails, not supplier SDK metadata."""
        return RoutingCapabilities(
            supported_modes=(TravelMode.WALKING, TravelMode.DRIVING, TravelMode.TRANSIT),
            max_origins=MAX_MATRIX_LOCATIONS,
            max_destinations=MAX_MATRIX_LOCATIONS,
            max_elements=self._max_elements_per_request,
            supports_departure_time=True,
        )

    async def compute_route_matrix(self, request: RouteMatrixRequest) -> RouteMatrixResult:
        """Return the complete matrix within one operation-wide wall-clock deadline."""
        started_at = time.monotonic()
        try:
            with anyio.fail_after(self._timeout_seconds):
                return await self._compute_route_matrix(request)
        except ProviderError:
            raise
        except TimeoutError:
            self._record_call(
                ProviderCallOutcome.TIMEOUT,
                duration_seconds=max(0.0, time.monotonic() - started_at),
            )
            raise _provider_error(ProviderErrorKind.TIMEOUT) from None

    async def _compute_route_matrix(self, request: RouteMatrixRequest) -> RouteMatrixResult:
        """Reserve all elements before I/O and discard request-local dedup state."""
        now = _require_utc(self._clock())
        _validate_departure_time(request, now)
        unique_origins, origin_expansion = _deduplicate_axis(request.origins)
        unique_destinations, destination_expansion = _deduplicate_axis(request.destinations)
        tiles = _tiles(
            len(unique_origins),
            len(unique_destinations),
            self._max_elements_per_http_call,
        )
        total_cost = len(unique_origins) * len(unique_destinations)
        if total_cost > self._max_elements_per_request:
            raise _provider_error(ProviderErrorKind.INVALID_REQUEST)
        await self._require_rate_limit_capacity(total_cost)

        unique_results: dict[tuple[int, int], _NormalizedElement] = {}
        for tile in tiles:
            tile_results = await self._resolve_tile_observed(
                request,
                unique_origins[tile.origin_start : tile.origin_end],
                unique_destinations[tile.destination_start : tile.destination_end],
            )
            for (local_origin, local_destination), element in tile_results.items():
                key = (
                    tile.origin_start + local_origin,
                    tile.destination_start + local_destination,
                )
                if key in unique_results:
                    raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
                unique_results[key] = element

        expected_unique_count = len(unique_origins) * len(unique_destinations)
        if len(unique_results) != expected_unique_count:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        retrieved_at = _require_utc(self._clock())
        source = SourceMetadata(
            provider_id=GOOGLE_MAPS_PROVIDER_ID,
            retrieved_at=retrieved_at,
            expires_at=retrieved_at + timedelta(seconds=self._result_freshness_seconds),
            source_url=_ROUTES_SOURCE_URL,
            attributions=(GOOGLE_MAPS_ATTRIBUTION,),
        )
        elements = tuple(
            _expand_element(
                request.origins[origin_index].waypoint_id,
                request.destinations[destination_index].waypoint_id,
                unique_results[
                    (origin_expansion[origin_index], destination_expansion[destination_index])
                ],
            )
            for origin_index in range(len(request.origins))
            for destination_index in range(len(request.destinations))
        )
        notices = (RouteNotice.WALKING_ROUTE_CAUTION,) if request.mode is TravelMode.WALKING else ()
        return RouteMatrixResult(
            mode=request.mode,
            origin_ids=tuple(waypoint.waypoint_id for waypoint in request.origins),
            destination_ids=tuple(waypoint.waypoint_id for waypoint in request.destinations),
            elements=elements,
            source=source,
            notices=notices,
        )

    async def _require_rate_limit_capacity(self, cost: int) -> None:
        try:
            decision = await self._rate_limiter.acquire(cost=cost)
        except Exception:
            self._record_rate_limit(ProviderRateLimitOutcome.ERROR)
            raise _provider_error(ProviderErrorKind.UNAVAILABLE) from None
        if not decision.allowed:
            self._record_rate_limit(ProviderRateLimitOutcome.REJECTED)
            raise _provider_error(
                ProviderErrorKind.RATE_LIMITED,
                retry_after_seconds=decision.retry_after_seconds,
            )
        self._record_rate_limit(ProviderRateLimitOutcome.ALLOWED)

    async def _resolve_tile_observed(
        self,
        request: RouteMatrixRequest,
        origins: Sequence[RouteWaypoint],
        destinations: Sequence[RouteWaypoint],
    ) -> dict[tuple[int, int], _NormalizedElement]:
        started_at = time.monotonic()
        try:
            payload = await self._fetch_tile(request, origins, destinations)
            result = _normalize_tile(payload, len(origins), len(destinations))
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

    async def _fetch_tile(
        self,
        request: RouteMatrixRequest,
        origins: Sequence[RouteWaypoint],
        destinations: Sequence[RouteWaypoint],
    ) -> object:
        body = _request_body(request, origins, destinations)
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self._api_key.get_secret_value(),
            "X-Goog-FieldMask": _FIELD_MASK,
        }
        try:
            async with self._http_client.stream(
                "POST",
                _ROUTE_MATRIX_URL,
                headers=headers,
                json=body,
                timeout=httpx.Timeout(self._timeout_seconds),
            ) as response:
                if response.status_code >= 300:
                    raise _http_error(response)
                content_type = response.headers.get("content-type", "")
                if not content_type.casefold().startswith("application/json"):
                    raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
                raw_body = bytearray()
                async for chunk in response.aiter_bytes():
                    raw_body.extend(chunk)
                    if len(raw_body) > _MAX_RESPONSE_BYTES:
                        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        except ProviderError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            raise _provider_error(ProviderErrorKind.TIMEOUT) from None
        except httpx.HTTPError:
            raise _provider_error(ProviderErrorKind.UNAVAILABLE) from None
        try:
            return json.loads(bytes(raw_body))
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE) from None

    def _record_call(self, outcome: ProviderCallOutcome, *, duration_seconds: float) -> None:
        try:
            self._telemetry.record_provider_call(
                service=ProviderService.ROUTING,
                operation=_OPERATION,
                outcome=outcome,
                duration_seconds=duration_seconds,
            )
        except Exception as error:
            _log_telemetry_failure(error)

    def _record_rate_limit(self, outcome: ProviderRateLimitOutcome) -> None:
        try:
            self._telemetry.record_provider_rate_limit(
                service=ProviderService.ROUTING,
                operation=_OPERATION,
                outcome=outcome,
            )
        except Exception as error:
            _log_telemetry_failure(error)


def _request_body(
    request: RouteMatrixRequest,
    origins: Sequence[RouteWaypoint],
    destinations: Sequence[RouteWaypoint],
) -> dict[str, object]:
    body: dict[str, object] = {
        "origins": [_route_matrix_origin(waypoint) for waypoint in origins],
        "destinations": [_route_matrix_destination(waypoint) for waypoint in destinations],
        "travelMode": {
            TravelMode.WALKING: "WALK",
            TravelMode.DRIVING: "DRIVE",
            TravelMode.TRANSIT: "TRANSIT",
        }[request.mode],
        "languageCode": request.locale,
    }
    if request.mode is TravelMode.DRIVING:
        body["routingPreference"] = "TRAFFIC_UNAWARE"
    if request.departure_at is not None:
        body["departureTime"] = _rfc3339(request.departure_at)
    return body


def _route_matrix_origin(waypoint: RouteWaypoint) -> dict[str, object]:
    return {"waypoint": _waypoint_payload(waypoint)}


def _route_matrix_destination(waypoint: RouteWaypoint) -> dict[str, object]:
    return {"waypoint": _waypoint_payload(waypoint)}


def _waypoint_payload(waypoint: RouteWaypoint) -> dict[str, object]:
    return {
        "location": {
            "latLng": {
                "latitude": waypoint.location.latitude,
                "longitude": waypoint.location.longitude,
            }
        }
    }


def _normalize_tile(
    payload: object,
    origin_count: int,
    destination_count: int,
) -> dict[tuple[int, int], _NormalizedElement]:
    try:
        elements = _GOOGLE_ELEMENTS.validate_python(payload, strict=True)
    except (TypeError, ValidationError, ValueError):
        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE) from None
    if len(elements) != origin_count * destination_count:
        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
    normalized: dict[tuple[int, int], _NormalizedElement] = {}
    for element in elements:
        if element.origin_index >= origin_count or element.destination_index >= destination_count:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        key = (element.origin_index, element.destination_index)
        if key in normalized:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        normalized[key] = _normalize_element(element)
    return normalized


def _normalize_element(element: _GoogleMatrixElement) -> _NormalizedElement:
    if element.status.code != 0:
        if element.distance_meters is not None or element.duration is not None:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        return _NormalizedElement(status=RouteElementStatus.UNAVAILABLE)
    if element.condition == "ROUTE_NOT_FOUND":
        if element.distance_meters is not None or element.duration is not None:
            raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
        return _NormalizedElement(status=RouteElementStatus.NO_ROUTE)
    if (
        element.condition != "ROUTE_EXISTS"
        or element.distance_meters is None
        or element.duration is None
    ):
        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
    return _NormalizedElement(
        status=RouteElementStatus.ROUTE_FOUND,
        distance_meters=element.distance_meters,
        duration_seconds=_duration_seconds(element.duration),
    )


def _duration_seconds(value: str) -> int:
    match = _DURATION_PATTERN.fullmatch(value)
    if match is None:
        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
    try:
        seconds = Decimal(value[:-1]).quantize(Decimal("1"), rounding=ROUND_CEILING)
    except (InvalidOperation, ValueError):
        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE) from None
    if not seconds.is_finite() or seconds < 0 or seconds > 2_147_483_647:
        raise _provider_error(ProviderErrorKind.INVALID_RESPONSE)
    return int(seconds)


def _expand_element(
    origin_id: str,
    destination_id: str,
    value: _NormalizedElement,
) -> RouteMatrixElement:
    return RouteMatrixElement(
        origin_id=origin_id,
        destination_id=destination_id,
        status=value.status,
        distance_meters=value.distance_meters,
        duration_seconds=value.duration_seconds,
    )


def _deduplicate_axis(
    waypoints: tuple[RouteWaypoint, ...],
) -> tuple[tuple[RouteWaypoint, ...], tuple[int, ...]]:
    unique: list[RouteWaypoint] = []
    expansion: list[int] = []
    seen: dict[tuple[float, float], int] = {}
    for waypoint in waypoints:
        key = (waypoint.location.latitude, waypoint.location.longitude)
        index = seen.get(key)
        if index is None:
            index = len(unique)
            seen[key] = index
            unique.append(waypoint)
        expansion.append(index)
    return tuple(unique), tuple(expansion)


def _tiles(origin_count: int, destination_count: int, max_elements: int) -> tuple[_Tile, ...]:
    origin_size, destination_size = _best_tile_shape(
        origin_count,
        destination_count,
        max_elements,
    )
    return tuple(
        _Tile(
            origin_start=origin_start,
            origin_end=min(origin_count, origin_start + origin_size),
            destination_start=destination_start,
            destination_end=min(destination_count, destination_start + destination_size),
        )
        for origin_start in range(0, origin_count, origin_size)
        for destination_start in range(0, destination_count, destination_size)
    )


def _best_tile_shape(
    origin_count: int,
    destination_count: int,
    max_elements: int,
) -> tuple[int, int]:
    candidates: list[tuple[tuple[int, int, int, int], tuple[int, int]]] = []
    for origin_size in range(1, min(origin_count, max_elements) + 1):
        destination_size = min(destination_count, max_elements // origin_size)
        if destination_size < 1:
            continue
        calls = math.ceil(origin_count / origin_size) * math.ceil(
            destination_count / destination_size
        )
        score = (calls, -(origin_size * destination_size), -origin_size, -destination_size)
        candidates.append((score, (origin_size, destination_size)))
    if not candidates:
        raise ValueError("routing matrix cannot be tiled")
    return min(candidates)[1]


def _validate_departure_time(request: RouteMatrixRequest, now: datetime) -> None:
    departure_at = request.departure_at
    if departure_at is None:
        return
    if request.mode is TravelMode.TRANSIT:
        if departure_at < now - timedelta(days=7) or departure_at > now + timedelta(days=100):
            raise _provider_error(ProviderErrorKind.INVALID_REQUEST)
    elif departure_at < now:
        raise _provider_error(ProviderErrorKind.INVALID_REQUEST)


def _rfc3339(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _http_error(response: httpx.Response) -> ProviderError:
    status = response.status_code
    retry_after = _retry_after_seconds(response.headers.get("retry-after"))
    if status in {400, 422}:
        kind = ProviderErrorKind.INVALID_REQUEST
    elif status == 401:
        kind = ProviderErrorKind.AUTHENTICATION
    elif status == 403:
        kind = ProviderErrorKind.PERMISSION_DENIED
    elif status == 429:
        kind = ProviderErrorKind.RATE_LIMITED
    elif status in {402, 409}:
        kind = ProviderErrorKind.QUOTA_EXHAUSTED
    else:
        kind = ProviderErrorKind.UNAVAILABLE
    return _provider_error(
        kind,
        retry_after_seconds=retry_after if kind is ProviderErrorKind.RATE_LIMITED else None,
    )


def _retry_after_seconds(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if 1 <= parsed <= 86_400 else None


def _provider_error(
    kind: ProviderErrorKind,
    *,
    retry_after_seconds: int | None = None,
) -> ProviderError:
    return ProviderError(
        service=ProviderService.ROUTING,
        operation=_OPERATION.value,
        kind=kind,
        retry_after_seconds=retry_after_seconds,
    )


def _require_utc(value: datetime) -> datetime:
    if value.utcoffset() != timedelta(0):
        raise ValueError("routing clock must return an aware UTC datetime")
    return value


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _log_telemetry_failure(error: Exception) -> None:
    logger.warning(
        "provider telemetry recording failed",
        extra={"error_code": "provider_telemetry_unavailable", "error_type": type(error).__name__},
    )


__all__ = ["GoogleRoutingAdapter"]
