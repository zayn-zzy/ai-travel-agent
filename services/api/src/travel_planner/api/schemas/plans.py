"""Public plan start, aggregate, and immutable version representations."""

# ruff: noqa: TC001 -- Pydantic resolves enum annotations at runtime.

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003 - Pydantic resolves at runtime
from typing import Annotated
from uuid import UUID  # noqa: TC003 - Pydantic resolves at runtime

from pydantic import BaseModel, ConfigDict, Field

from travel_planner.persistence.planning_models import (
    ItineraryItemKind,
    ItineraryItemStatus,
    PlanBudgetStatus,
    PlanningJobStatus,
    PlanStatus,
    PlanValidationStatus,
    PlanVersionTrigger,
)


class PlanSchema(BaseModel):
    """Strict API schema base."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlanStartResponse(PlanSchema):
    """Identifiers returned immediately after durable enqueue."""

    plan_id: UUID
    job_id: UUID
    status: PlanningJobStatus
    events_url: str
    replayed: bool


class PlanResponse(PlanSchema):
    """Mutable aggregate pointer without embedding the potentially large graph."""

    id: UUID
    trip_id: UUID
    status: PlanStatus
    trip_revision: Annotated[int, Field(ge=1)]
    current_version_no: int | None
    current_job_id: UUID | None
    created_at: datetime
    updated_at: datetime


class PlanVersionSummary(PlanSchema):
    """Small version-list row."""

    id: UUID
    version_no: Annotated[int, Field(ge=1)]
    trigger: PlanVersionTrigger
    summary: str
    validation_status: PlanValidationStatus
    budget_status: PlanBudgetStatus
    total_cost_lower_minor: Annotated[int, Field(ge=0)]
    total_cost_upper_minor: Annotated[int, Field(ge=0)]
    currency: str
    timezone: str
    created_at: datetime


class PlanVersionPage(PlanSchema):
    """Newest-first immutable version page."""

    items: list[PlanVersionSummary]
    next_cursor: int | None = None


class CoordinatesResponse(PlanSchema):
    """WGS84 coordinates detached from an external provider DTO."""

    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


class WeatherResponse(PlanSchema):
    """Labeled weather fact or explicit unavailability."""

    kind: str
    condition: str | None = None
    temperature_min_celsius: float | None = None
    temperature_max_celsius: float | None = None
    precipitation_probability_percent: float | None = None
    precipitation_millimeters: float | None = None
    wind_speed_kph: float | None = None
    unavailable_reason: str | None = None
    source_key: str | None = None


class ItineraryItemResponse(PlanSchema):
    """One immutable itinerary item including map-safe location data."""

    id: UUID
    place_id: UUID | None
    provider_reference_id: UUID | None
    provider_place_id: str | None
    coordinates: CoordinatesResponse | None
    kind: ItineraryItemKind
    title: str
    start_at: datetime
    end_at: datetime
    duration_minutes: int
    transport_mode: str | None
    travel_minutes: int | None
    distance_meters: int | None
    sequence: int
    locked: bool
    status: ItineraryItemStatus
    notes: str | None


class ItineraryDayResponse(PlanSchema):
    """One destination-local day with ordered items."""

    id: UUID
    local_date: date
    ordinal: int
    theme: str | None
    notes: str | None
    weather: WeatherResponse | None
    warnings: list[str]
    items: list[ItineraryItemResponse]


class CostItemResponse(PlanSchema):
    """One deterministic displayed cost line."""

    id: UUID
    day_id: UUID | None
    itinerary_item_id: UUID | None
    category: str
    description: str
    lower_minor: int
    upper_minor: int
    currency: str
    confidence: str
    pricing_basis: str
    quantity: int
    source_id: UUID | None


class SourceAttributionResponse(PlanSchema):
    """Safe provider attribution metadata."""

    text: str
    url: str | None = None


class SourceFactResponse(PlanSchema):
    """A version fact backed by one source."""

    entity_type: str
    entity_id: UUID
    fact_kind: str


class PlanSourceResponse(PlanSchema):
    """Freshness, licensing policy, attribution, and bound facts."""

    id: UUID
    provider_id: str
    storage_policy: str
    source_url: str | None
    retrieved_at: datetime
    expires_at: datetime
    attributions: list[SourceAttributionResponse]
    snapshot_hash: str | None
    facts: list[SourceFactResponse]


class PlanVersionDetail(PlanVersionSummary):
    """Complete published graph used by itinerary, budget, and map views."""

    plan_id: UUID
    based_on_version_id: UUID | None
    assumptions: list[str]
    warnings: list[str]
    days: list[ItineraryDayResponse]
    cost_items: list[CostItemResponse]
    sources: list[PlanSourceResponse]


__all__ = [
    "CoordinatesResponse",
    "CostItemResponse",
    "ItineraryDayResponse",
    "ItineraryItemResponse",
    "PlanResponse",
    "PlanSourceResponse",
    "PlanStartResponse",
    "PlanVersionDetail",
    "PlanVersionPage",
    "PlanVersionSummary",
    "SourceAttributionResponse",
    "SourceFactResponse",
    "WeatherResponse",
]
