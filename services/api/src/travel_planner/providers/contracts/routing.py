"""Provider-neutral route-matrix capability and result contracts."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from typing import Annotated, Protocol, runtime_checkable

from pydantic import AwareDatetime, Field, field_validator, model_validator

from travel_planner.providers.contracts.common import (
    GeoPoint,
    LocaleCode,
    ProviderDTO,
    SourceMetadata,
)

MAX_MATRIX_LOCATIONS = 10
MAX_MATRIX_ELEMENTS = MAX_MATRIX_LOCATIONS * MAX_MATRIX_LOCATIONS


class TravelMode(str, Enum):
    """MVP transport modes understood by deterministic planning."""

    WALKING = "walking"
    DRIVING = "driving"
    TRANSIT = "transit"


class RouteElementStatus(str, Enum):
    """Expected per-pair outcomes in a partial route matrix."""

    ROUTE_FOUND = "route_found"
    NO_ROUTE = "no_route"
    UNAVAILABLE = "unavailable"


class RouteNotice(str, Enum):
    """Provider-neutral safety notices that consumers must render."""

    WALKING_ROUTE_CAUTION = "walking_route_caution"


class RouteWaypoint(ProviderDTO):
    """A caller-owned matrix identifier paired with a coordinate."""

    waypoint_id: Annotated[
        str,
        Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"),
    ]
    location: GeoPoint


class RoutingCapabilities(ProviderDTO):
    """Neutral limits used to split work before calling an adapter."""

    supported_modes: Annotated[tuple[TravelMode, ...], Field(min_length=1, max_length=3)]
    max_origins: Annotated[int, Field(strict=True, ge=1, le=MAX_MATRIX_LOCATIONS)]
    max_destinations: Annotated[int, Field(strict=True, ge=1, le=MAX_MATRIX_LOCATIONS)]
    max_elements: Annotated[int, Field(strict=True, ge=1, le=MAX_MATRIX_ELEMENTS)]
    supports_departure_time: bool

    @model_validator(mode="after")
    def validate_capabilities(self) -> RoutingCapabilities:
        if len(set(self.supported_modes)) != len(self.supported_modes):
            raise ValueError("supported route modes must be unique")
        if self.max_elements > self.max_origins * self.max_destinations:
            raise ValueError("max_elements cannot exceed the declared matrix dimensions")
        return self


class RouteMatrixRequest(ProviderDTO):
    """A bounded matrix request using caller identifiers rather than SDK objects."""

    origins: Annotated[
        tuple[RouteWaypoint, ...],
        Field(min_length=1, max_length=MAX_MATRIX_LOCATIONS),
    ]
    destinations: Annotated[
        tuple[RouteWaypoint, ...],
        Field(min_length=1, max_length=MAX_MATRIX_LOCATIONS),
    ]
    mode: TravelMode
    departure_at: AwareDatetime | None = None
    locale: LocaleCode = "zh-CN"

    @field_validator("departure_at")
    @classmethod
    def require_utc_departure(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() != timedelta(0):
            raise ValueError("departure_at must use UTC")
        return value

    @model_validator(mode="after")
    def validate_waypoint_ids(self) -> RouteMatrixRequest:
        origin_ids = [waypoint.waypoint_id for waypoint in self.origins]
        destination_ids = [waypoint.waypoint_id for waypoint in self.destinations]
        if len(set(origin_ids)) != len(origin_ids):
            raise ValueError("origin waypoint IDs must be unique")
        if len(set(destination_ids)) != len(destination_ids):
            raise ValueError("destination waypoint IDs must be unique")
        if len(self.origins) * len(self.destinations) > MAX_MATRIX_ELEMENTS:
            raise ValueError(f"route matrix cannot exceed {MAX_MATRIX_ELEMENTS} elements")
        return self


class RouteMatrixElement(ProviderDTO):
    """One route estimate or an explicit missing/degraded pair."""

    origin_id: Annotated[str, Field(min_length=1, max_length=64)]
    destination_id: Annotated[str, Field(min_length=1, max_length=64)]
    status: RouteElementStatus
    distance_meters: Annotated[int, Field(strict=True, ge=0)] | None = None
    duration_seconds: Annotated[int, Field(strict=True, ge=0)] | None = None

    @model_validator(mode="after")
    def validate_status_values(self) -> RouteMatrixElement:
        has_values = self.distance_meters is not None and self.duration_seconds is not None
        if self.status is RouteElementStatus.ROUTE_FOUND and not has_values:
            raise ValueError("route_found requires distance and duration")
        if self.status is not RouteElementStatus.ROUTE_FOUND and (
            self.distance_meters is not None or self.duration_seconds is not None
        ):
            raise ValueError("missing routes cannot include distance or duration")
        return self


class RouteMatrixResult(ProviderDTO):
    """A complete, self-describing matrix with one element for every pair."""

    mode: TravelMode
    origin_ids: Annotated[
        tuple[str, ...],
        Field(min_length=1, max_length=MAX_MATRIX_LOCATIONS),
    ]
    destination_ids: Annotated[
        tuple[str, ...],
        Field(min_length=1, max_length=MAX_MATRIX_LOCATIONS),
    ]
    elements: Annotated[
        tuple[RouteMatrixElement, ...],
        Field(min_length=1, max_length=MAX_MATRIX_ELEMENTS),
    ]
    source: SourceMetadata
    notices: Annotated[tuple[RouteNotice, ...], Field(max_length=5)] = ()

    @model_validator(mode="after")
    def validate_complete_matrix(self) -> RouteMatrixResult:
        if len(set(self.origin_ids)) != len(self.origin_ids):
            raise ValueError("result origin IDs must be unique")
        if len(set(self.destination_ids)) != len(self.destination_ids):
            raise ValueError("result destination IDs must be unique")

        expected_pairs = {
            (origin_id, destination_id)
            for origin_id in self.origin_ids
            for destination_id in self.destination_ids
        }
        actual_pairs = {(element.origin_id, element.destination_id) for element in self.elements}
        if len(actual_pairs) != len(self.elements):
            raise ValueError("route matrix pairs must be unique")
        if actual_pairs != expected_pairs:
            raise ValueError("route matrix must contain every declared origin/destination pair")
        if len(set(self.notices)) != len(self.notices):
            raise ValueError("route notices must be unique")
        return self


@runtime_checkable
class RoutingProvider(Protocol):
    """Port implemented by any route-matrix adapter."""

    async def get_capabilities(self) -> RoutingCapabilities:
        """Return supported modes and adapter batching limits."""
        ...

    async def compute_route_matrix(self, request: RouteMatrixRequest) -> RouteMatrixResult:
        """Return a normalized complete matrix, including degraded pairs."""
        ...
