"""Strict application-owned values accepted by the plan publication boundary."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date  # noqa: TC003 - Pydantic resolves at runtime
from typing import Annotated
from uuid import UUID  # noqa: TC003 - Pydantic resolves at runtime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, model_validator

from travel_planner.persistence.planning_models import (
    ItineraryItemKind,
    ItineraryItemStatus,
    PlanBudgetStatus,
    PlanValidationStatus,
    PlanVersionTrigger,
)


class PublicationValue(BaseModel):
    """Reject unreviewed fields before an immutable snapshot transaction."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
        validate_default=True,
    )


class PublicationAttribution(PublicationValue):
    """Safe plain-text attribution persisted without provider HTML."""

    text: Annotated[str, Field(min_length=1, max_length=500)]
    url: HttpUrl | None = None


class PublicationSource(PublicationValue):
    """Source metadata; never carries a raw provider payload."""

    key: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    provider_id: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")]
    storage_policy: Annotated[
        str,
        Field(pattern=r"^(application_owned|licensed_persistent|reference_only)$"),
    ]
    source_url: HttpUrl | None = None
    retrieved_at: AwareDatetime
    expires_at: AwareDatetime
    attributions: Annotated[tuple[PublicationAttribution, ...], Field(max_length=20)] = ()
    snapshot_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    scopes: Annotated[tuple[str, ...], Field(max_length=20)] = ()

    @model_validator(mode="after")
    def validate_freshness(self) -> PublicationSource:
        if self.retrieved_at.utcoffset() is None or self.expires_at.utcoffset() is None:
            raise ValueError("source timestamps must be timezone-aware")
        if self.expires_at <= self.retrieved_at:
            raise ValueError("source expiry must follow retrieval")
        return self


class PublicationWeather(PublicationValue):
    """One day of labelled forecast/climate data suitable for UI display."""

    kind: Annotated[str, Field(pattern=r"^(forecast|climate_normal|unavailable)$")]
    condition: Annotated[str | None, Field(max_length=64)] = None
    temperature_min_celsius: float | None = None
    temperature_max_celsius: float | None = None
    precipitation_probability_percent: Annotated[float | None, Field(ge=0, le=100)] = None
    precipitation_millimeters: Annotated[float | None, Field(ge=0)] = None
    wind_speed_kph: Annotated[float | None, Field(ge=0)] = None
    unavailable_reason: Annotated[str | None, Field(max_length=64)] = None
    source_key: Annotated[str | None, Field(min_length=1, max_length=64)] = None

    @model_validator(mode="after")
    def validate_weather_shape(self) -> PublicationWeather:
        if self.kind == "unavailable":
            if self.unavailable_reason is None:
                raise ValueError("unavailable weather requires a reason")
            return self
        if self.temperature_min_celsius is None or self.temperature_max_celsius is None:
            raise ValueError("available weather requires a temperature range")
        if self.temperature_min_celsius > self.temperature_max_celsius:
            raise ValueError("weather minimum cannot exceed maximum")
        if self.source_key is None:
            raise ValueError("available weather requires a source")
        return self


class PublicationItem(PublicationValue):
    """One already-composed and deterministically validated itinerary item."""

    key: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    kind: ItineraryItemKind
    title: Annotated[str, Field(min_length=1, max_length=300)]
    start_at: AwareDatetime
    end_at: AwareDatetime
    duration_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)]
    sequence: Annotated[int, Field(strict=True, ge=1)]
    place_id: UUID | None = None
    provider_reference_id: UUID | None = None
    provider_place_id: Annotated[str | None, Field(min_length=1, max_length=600)] = None
    latitude: Annotated[float | None, Field(ge=-90, le=90, allow_inf_nan=False)] = None
    longitude: Annotated[float | None, Field(ge=-180, le=180, allow_inf_nan=False)] = None
    transport_mode: Annotated[str | None, Field(max_length=32)] = None
    travel_minutes: Annotated[int | None, Field(strict=True, ge=0, le=1440)] = None
    distance_meters: Annotated[int | None, Field(strict=True, ge=0)] = None
    locked: bool = False
    status: ItineraryItemStatus = ItineraryItemStatus.PLANNED
    notes: Annotated[str | None, Field(max_length=2000)] = None
    source_keys: Annotated[tuple[str, ...], Field(max_length=20)] = ()

    @model_validator(mode="after")
    def validate_interval(self) -> PublicationItem:
        if self.end_at <= self.start_at:
            raise ValueError("item end must follow start")
        if len(set(self.source_keys)) != len(self.source_keys):
            raise ValueError("item source keys must be unique")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("item coordinates must be supplied as a pair")
        return self


class PublicationDay(PublicationValue):
    """One ordered day and its immutable item collection."""

    key: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    local_date: date
    ordinal: Annotated[int, Field(strict=True, ge=1)]
    theme: Annotated[str | None, Field(max_length=300)] = None
    start_place_id: UUID | None = None
    notes: Annotated[str | None, Field(max_length=2000)] = None
    weather: PublicationWeather | None = None
    warnings: Annotated[tuple[str, ...], Field(max_length=50)] = ()
    source_keys: Annotated[tuple[str, ...], Field(max_length=20)] = ()
    items: Annotated[tuple[PublicationItem, ...], Field(max_length=20)]

    @model_validator(mode="after")
    def validate_items(self) -> PublicationDay:
        if len({item.key for item in self.items}) != len(self.items):
            raise ValueError("item keys must be unique within a day")
        if len({item.sequence for item in self.items}) != len(self.items):
            raise ValueError("item sequences must be unique within a day")
        if len(set(self.source_keys)) != len(self.source_keys):
            raise ValueError("day source keys must be unique")
        return self


class PublicationStageAudit(PublicationValue):
    """Bounded usage metadata for one stage, never raw model output."""

    stage: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
    model_calls: Annotated[int, Field(strict=True, ge=0)] = 0
    input_tokens: Annotated[int, Field(strict=True, ge=0)] = 0
    output_tokens: Annotated[int, Field(strict=True, ge=0)] = 0
    cost_microusd: Annotated[int, Field(strict=True, ge=0)] = 0
    tool_calls: Annotated[int, Field(strict=True, ge=0)] = 0
    elapsed_milliseconds: Annotated[int, Field(strict=True, ge=0)] = 0


class PublicationRunAudit(PublicationValue):
    """Privacy-minimized complete workflow audit."""

    input_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    model: Annotated[str, Field(min_length=1, max_length=128)]
    prompt_version: Annotated[str, Field(min_length=1, max_length=64)] = "m3"
    stages: Annotated[tuple[PublicationStageAudit, ...], Field(max_length=20)] = ()
    total_input_tokens: Annotated[int, Field(strict=True, ge=0)] = 0
    total_output_tokens: Annotated[int, Field(strict=True, ge=0)] = 0
    total_cost_microusd: Annotated[int, Field(strict=True, ge=0)] = 0
    total_tool_calls: Annotated[int, Field(strict=True, ge=0)] = 0
    wall_clock_milliseconds: Annotated[int, Field(strict=True, ge=0)] = 0
    repair_attempts: Annotated[int, Field(strict=True, ge=0)] = 0


class PublicationCostItem(PublicationValue):
    """One deterministic budget-engine output line."""

    key: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    day_key: Annotated[str | None, Field(min_length=1, max_length=64)] = None
    item_key: Annotated[str | None, Field(min_length=1, max_length=64)] = None
    category: Annotated[str, Field(min_length=1, max_length=64)]
    description: Annotated[str, Field(min_length=1, max_length=500)]
    lower_minor: Annotated[int, Field(strict=True, ge=0)]
    upper_minor: Annotated[int, Field(strict=True, ge=0)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    confidence: Annotated[str, Field(min_length=1, max_length=32)]
    pricing_basis: Annotated[str, Field(min_length=1, max_length=32)]
    quantity: Annotated[int, Field(strict=True, ge=1)] = 1
    source_key: Annotated[str | None, Field(min_length=1, max_length=64)] = None

    @model_validator(mode="after")
    def validate_range(self) -> PublicationCostItem:
        if self.upper_minor < self.lower_minor:
            raise ValueError("cost upper bound cannot be below lower bound")
        return self


class PlanPublicationDraft(PublicationValue):
    """Complete validated data accepted by the atomic publication transaction."""

    trigger: PlanVersionTrigger = PlanVersionTrigger.INITIAL
    trip_revision: Annotated[int, Field(strict=True, ge=1)]
    based_on_version_id: UUID | None = None
    summary: Annotated[str, Field(min_length=1, max_length=5000)]
    assumptions: Annotated[tuple[str, ...], Field(max_length=50)] = ()
    warnings: Annotated[tuple[str, ...], Field(max_length=50)] = ()
    validation_status: PlanValidationStatus
    budget_status: PlanBudgetStatus
    total_cost_lower_minor: Annotated[int, Field(strict=True, ge=0)]
    total_cost_upper_minor: Annotated[int, Field(strict=True, ge=0)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    timezone: Annotated[str, Field(min_length=1, max_length=64)]
    sources: Annotated[tuple[PublicationSource, ...], Field(max_length=100)] = ()
    days: Annotated[tuple[PublicationDay, ...], Field(min_length=1, max_length=31)]
    cost_items: Annotated[tuple[PublicationCostItem, ...], Field(max_length=200)] = ()
    audit: PublicationRunAudit | None = None

    @model_validator(mode="after")
    def validate_graph(self) -> PlanPublicationDraft:
        if self.total_cost_upper_minor < self.total_cost_lower_minor:
            raise ValueError("plan cost upper bound cannot be below lower bound")
        try:
            destination_timezone = ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA identifier") from None
        if any(
            item.start_at.astimezone(destination_timezone).date() != day.local_date
            or item.end_at.astimezone(destination_timezone).date() != day.local_date
            for day in self.days
            for item in day.items
        ):
            raise ValueError("item timestamps must remain within the destination-local day")
        if len({source.key for source in self.sources}) != len(self.sources):
            raise ValueError("source keys must be unique")
        if len({day.key for day in self.days}) != len(self.days):
            raise ValueError("day keys must be unique")
        if len({day.ordinal for day in self.days}) != len(self.days):
            raise ValueError("day ordinals must be unique")
        if len({day.local_date for day in self.days}) != len(self.days):
            raise ValueError("day dates must be unique")
        all_items = [item for day in self.days for item in day.items]
        if len({item.key for item in all_items}) != len(all_items):
            raise ValueError("item keys must be unique across a version")
        if len({cost.key for cost in self.cost_items}) != len(self.cost_items):
            raise ValueError("cost keys must be unique")

        source_keys = {source.key for source in self.sources}
        used_source_keys = {
            source_key
            for day in self.days
            for source_key in (
                *((day.weather.source_key,) if day.weather is not None else ()),
                *day.source_keys,
                *(source for item in day.items for source in item.source_keys),
            )
            if source_key is not None
        } | {cost.source_key for cost in self.cost_items if cost.source_key is not None}
        if not used_source_keys <= source_keys:
            raise ValueError("publication facts reference an unknown source")

        day_keys = {day.key for day in self.days}
        item_keys = {item.key for item in all_items}
        if any(
            cost.day_key is not None and cost.day_key not in day_keys for cost in self.cost_items
        ):
            raise ValueError("cost item references an unknown day")
        if any(
            cost.item_key is not None and cost.item_key not in item_keys for cost in self.cost_items
        ):
            raise ValueError("cost item references an unknown itinerary item")
        day_key_by_item = {item.key: day.key for day in self.days for item in day.items}
        if any(
            cost.day_key is not None
            and cost.item_key is not None
            and day_key_by_item[cost.item_key] != cost.day_key
            for cost in self.cost_items
        ):
            raise ValueError("cost item and itinerary item must belong to the same day")
        return self


@dataclass(frozen=True, slots=True)
class PublishedVersion:
    """Minimal publication result returned to a worker outside the transaction."""

    id: UUID
    plan_id: UUID
    job_id: UUID
    version_no: int


__all__ = [
    "PlanPublicationDraft",
    "PublicationAttribution",
    "PublicationCostItem",
    "PublicationDay",
    "PublicationItem",
    "PublicationRunAudit",
    "PublicationSource",
    "PublicationStageAudit",
    "PublicationWeather",
    "PublishedVersion",
]
