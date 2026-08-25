"""Provider-neutral place search and details contracts."""

from __future__ import annotations

from datetime import time  # noqa: TC003 - Pydantic resolves the annotation at runtime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Protocol, runtime_checkable
from uuid import UUID  # noqa: TC003 - Pydantic resolves the annotation at runtime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, HttpUrl, field_validator, model_validator

from travel_planner.providers.contracts.common import (
    GeoCircle,
    GeoPoint,
    LocaleCode,
    ProviderDTO,
    ProviderReference,
    RegionCode,
    SourceMetadata,
)


class PlaceCategory(str, Enum):
    """Small cross-provider taxonomy used by planning and search."""

    ATTRACTION = "attraction"
    CULTURE = "culture"
    NATURE = "nature"
    FOOD = "food"
    SHOPPING = "shopping"
    LODGING = "lodging"
    TRANSPORT = "transport"
    ENTERTAINMENT = "entertainment"
    OTHER = "other"


class PriceLevel(str, Enum):
    """Normalized relative price bands rather than provider numeric values."""

    FREE = "free"
    INEXPENSIVE = "inexpensive"
    MODERATE = "moderate"
    EXPENSIVE = "expensive"
    VERY_EXPENSIVE = "very_expensive"


class PlaceSearchRequest(ProviderDTO):
    """Bounded text search or location-scoped category search."""

    query: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    locale: LocaleCode = "zh-CN"
    region_code: RegionCode | None = "JP"
    location_bias: GeoCircle | None = None
    categories: Annotated[tuple[PlaceCategory, ...], Field(max_length=10)] = ()
    limit: Annotated[int, Field(strict=True, ge=1, le=20)] = 10

    @field_validator("categories")
    @classmethod
    def require_unique_categories(
        cls,
        value: tuple[PlaceCategory, ...],
    ) -> tuple[PlaceCategory, ...]:
        if len(set(value)) != len(value):
            raise ValueError("place categories must be unique")
        return value

    @model_validator(mode="after")
    def validate_search_shape(self) -> PlaceSearchRequest:
        if self.query is None and not self.categories:
            raise ValueError("place search requires query or categories")
        if self.query is None and self.location_bias is None:
            raise ValueError("category-only place search requires a location bias")
        return self


class PlaceAutocompleteRequest(ProviderDTO):
    """Return suggestions within one caller-owned autocomplete session."""

    input_text: Annotated[str, Field(min_length=1, max_length=500)]
    session_id: UUID
    locale: LocaleCode = "zh-CN"
    region_code: RegionCode | None = "JP"
    location_bias: GeoCircle | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=10)] = 5


class PlaceDetailsRequest(ProviderDTO):
    """Look up one opaque place reference without exposing an SDK request type."""

    reference: ProviderReference
    locale: LocaleCode = "zh-CN"
    autocomplete_session_id: UUID | None = None


class OpeningPeriod(ProviderDTO):
    """One recurring local weekly opening interval; Monday is day zero."""

    opens_day: Annotated[int, Field(strict=True, ge=0, le=6)]
    opens_at: time
    closes_day: Annotated[int, Field(strict=True, ge=0, le=6)]
    closes_at: time

    @field_validator("opens_at", "closes_at")
    @classmethod
    def require_local_wall_time(cls, value: time) -> time:
        if value.tzinfo is not None:
            raise ValueError("opening periods use local wall-clock times")
        return value

    @model_validator(mode="after")
    def reject_zero_length_period(self) -> OpeningPeriod:
        if self.opens_day == self.closes_day and self.opens_at == self.closes_at:
            raise ValueError("opening period cannot have zero length")
        return self


class PlaceSummary(ProviderDTO):
    """Minimum normalized place used for candidate ranking and selection."""

    reference: ProviderReference
    name_display: Annotated[str, Field(min_length=1, max_length=300)]
    name_local: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    formatted_address: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    location: GeoPoint
    categories: Annotated[tuple[PlaceCategory, ...], Field(min_length=1, max_length=10)]
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_source_and_categories(self) -> PlaceSummary:
        if self.reference.provider_id != self.source.provider_id:
            raise ValueError("place reference and source provider must match")
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("place categories must be unique")
        return self


class PlaceSuggestion(ProviderDTO):
    """A lightweight autocomplete candidate without assuming details fields."""

    reference: ProviderReference
    name_display: Annotated[str, Field(min_length=1, max_length=300)]
    secondary_text: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    categories: Annotated[tuple[PlaceCategory, ...], Field(max_length=10)] = ()
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_source_and_categories(self) -> PlaceSuggestion:
        if self.reference.provider_id != self.source.provider_id:
            raise ValueError("place suggestion reference and source provider must match")
        if len(set(self.categories)) != len(self.categories):
            raise ValueError("place suggestion categories must be unique")
        return self


class PlaceDetails(PlaceSummary):
    """Normalized external facts available for one selected place."""

    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    regular_opening_hours: Annotated[tuple[OpeningPeriod, ...], Field(max_length=100)] | None = None
    price_level: PriceLevel | None = None
    rating: (
        Annotated[
            Decimal,
            Field(strict=True, ge=Decimal("0"), le=Decimal("5"), max_digits=3, decimal_places=2),
        ]
        | None
    ) = None
    review_count: Annotated[int, Field(strict=True, ge=0)] | None = None
    website_url: HttpUrl | None = None
    phone_number: Annotated[str, Field(min_length=1, max_length=50)] | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA identifier") from None
        return value


class PlaceSearchResult(ProviderDTO):
    """A finite ordered set of normalized place candidates."""

    items: Annotated[tuple[PlaceSummary, ...], Field(max_length=20)] = ()
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_items(self) -> PlaceSearchResult:
        references = {
            (item.reference.provider_id, item.reference.external_id) for item in self.items
        }
        if len(references) != len(self.items):
            raise ValueError("place search references must be unique")
        if any(item.source.provider_id != self.source.provider_id for item in self.items):
            raise ValueError("place search items and result source provider must match")
        return self


class PlaceAutocompleteResult(ProviderDTO):
    """A finite ordered suggestion list with freshness even when it is empty."""

    items: Annotated[tuple[PlaceSuggestion, ...], Field(max_length=10)] = ()
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_items(self) -> PlaceAutocompleteResult:
        references = {
            (item.reference.provider_id, item.reference.external_id) for item in self.items
        }
        if len(references) != len(self.items):
            raise ValueError("place autocomplete references must be unique")
        if any(item.source.provider_id != self.source.provider_id for item in self.items):
            raise ValueError("place autocomplete items and result source provider must match")
        return self


class PlaceDetailsStatus(str, Enum):
    """Expected details lookup outcomes."""

    FOUND = "found"
    NOT_FOUND = "not_found"


class PlaceDetailsResult(ProviderDTO):
    """Details lookup with explicit negative-result source metadata."""

    status: PlaceDetailsStatus
    reference: ProviderReference
    place: PlaceDetails | None = None
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_status_payload(self) -> PlaceDetailsResult:
        if self.reference.provider_id != self.source.provider_id:
            raise ValueError("details reference and result source provider must match")
        if self.status is PlaceDetailsStatus.FOUND:
            if self.place is None:
                raise ValueError("found place details require a place")
            if self.place.reference != self.reference or self.place.source != self.source:
                raise ValueError("found place details must match reference and source")
        elif self.place is not None:
            raise ValueError("not_found place details cannot contain a place")
        return self


@runtime_checkable
class PlacesProvider(Protocol):
    """Port implemented by any place search adapter."""

    async def autocomplete_places(
        self,
        request: PlaceAutocompleteRequest,
    ) -> PlaceAutocompleteResult:
        """Return lightweight suggestions within the supplied logical session."""
        ...

    async def search_places(self, request: PlaceSearchRequest) -> PlaceSearchResult:
        """Return normalized matches in provider relevance order."""
        ...

    async def get_place_details(self, request: PlaceDetailsRequest) -> PlaceDetailsResult:
        """Return normalized details or an explicit, cacheable not-found outcome."""
        ...
