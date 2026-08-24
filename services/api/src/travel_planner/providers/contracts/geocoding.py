"""Provider-neutral forward-geocoding contracts."""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Annotated, Protocol, runtime_checkable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from travel_planner.providers.contracts.common import (
    GeoCircle,
    GeoPoint,
    LocaleCode,
    ProviderDTO,
    ProviderReference,
    RegionCode,
    SourceMetadata,
)


class GeocodeGranularity(str, Enum):
    """Normalized precision of a geocoding candidate."""

    COUNTRY = "country"
    REGION = "region"
    CITY = "city"
    DISTRICT = "district"
    STREET = "street"
    ADDRESS = "address"
    POINT_OF_INTEREST = "point_of_interest"
    UNKNOWN = "unknown"


class GeocodeStatus(str, Enum):
    """Expected resolution outcomes that do not represent provider failures."""

    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    NO_RESULT = "no_result"


class GeocodeContentLevel(str, Enum):
    """How much supplier content is present on a normalized candidate."""

    FULL = "full"
    COORDINATES_ONLY = "coordinates_only"


class GeocodeTextOrigin(str, Enum):
    """Distinguish supplier text from the initiating user's own query."""

    PROVIDER = "provider"
    USER_INPUT = "user_input"


class GeocodeRequest(ProviderDTO):
    """Resolve bounded user text into zero or more geographic candidates."""

    query: Annotated[str, Field(min_length=1, max_length=500)]
    locale: LocaleCode = "zh-CN"
    region_code: RegionCode | None = "JP"
    location_bias: GeoCircle | None = None
    accept_coordinates_only: bool = False
    # Ambiguity is a first-class result and therefore requires room for at least
    # two candidates. A limit of one would silently turn an ambiguous response
    # into a false unique match.
    max_results: Annotated[int, Field(strict=True, ge=2, le=10)] = 5


class GeocodeCandidate(ProviderDTO):
    """One normalized address or destination candidate."""

    reference: ProviderReference
    name_display: Annotated[str, Field(min_length=1, max_length=500)]
    name_local: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    formatted_address: Annotated[str, Field(min_length=1, max_length=500)] | None
    location: GeoPoint
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    granularity: GeocodeGranularity
    country_code: RegionCode | None = None
    administrative_area: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    locality: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    partial_match: bool = False
    confidence: (
        Annotated[
            Decimal,
            Field(strict=True, ge=Decimal("0"), le=Decimal("1"), decimal_places=4),
        ]
        | None
    ) = None
    content_level: GeocodeContentLevel = GeocodeContentLevel.FULL
    text_origin: GeocodeTextOrigin = GeocodeTextOrigin.PROVIDER
    source: SourceMetadata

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

    @field_validator("confidence")
    @classmethod
    def require_finite_confidence(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("confidence must be finite")
        return value

    @model_validator(mode="after")
    def validate_source_provider(self) -> GeocodeCandidate:
        if self.reference.provider_id != self.source.provider_id:
            raise ValueError("geocode reference and source provider must match")
        if self.content_level is GeocodeContentLevel.FULL:
            if self.formatted_address is None:
                raise ValueError("full geocode candidates require a formatted address")
            if self.text_origin is not GeocodeTextOrigin.PROVIDER:
                raise ValueError("full geocode candidate text must come from the provider")
            return self

        if self.text_origin is not GeocodeTextOrigin.USER_INPUT:
            raise ValueError("coordinate-only candidate text must be marked as user input")
        if self.formatted_address is not None:
            raise ValueError("coordinate-only candidates cannot include a formatted address")
        if self.granularity is not GeocodeGranularity.UNKNOWN:
            raise ValueError("coordinate-only candidates must use unknown granularity")
        if self.partial_match:
            raise ValueError("coordinate-only candidates cannot claim a partial supplier match")
        if any(
            value is not None
            for value in (
                self.name_local,
                self.timezone,
                self.country_code,
                self.administrative_area,
                self.locality,
                self.confidence,
            )
        ):
            raise ValueError("coordinate-only candidates cannot include uncached details")
        return self


class GeocodeResult(ProviderDTO):
    """Explicitly distinguish a unique match, ambiguity, and no result."""

    status: GeocodeStatus
    candidates: Annotated[tuple[GeocodeCandidate, ...], Field(max_length=10)] = ()
    source: SourceMetadata

    @model_validator(mode="after")
    def validate_status_cardinality(self) -> GeocodeResult:
        candidate_count = len(self.candidates)
        if self.status is GeocodeStatus.MATCHED and candidate_count != 1:
            raise ValueError("matched geocoding requires exactly one candidate")
        if self.status is GeocodeStatus.AMBIGUOUS and candidate_count < 2:
            raise ValueError("ambiguous geocoding requires at least two candidates")
        if self.status is GeocodeStatus.NO_RESULT and candidate_count != 0:
            raise ValueError("no_result geocoding cannot contain candidates")

        references = {
            (candidate.reference.provider_id, candidate.reference.external_id)
            for candidate in self.candidates
        }
        if len(references) != candidate_count:
            raise ValueError("geocoding candidate references must be unique")
        if any(
            candidate.source.provider_id != self.source.provider_id for candidate in self.candidates
        ):
            raise ValueError("geocoding candidates and result source provider must match")
        return self


@runtime_checkable
class GeocodingProvider(Protocol):
    """Port implemented by any destination geocoding adapter."""

    async def geocode(self, request: GeocodeRequest) -> GeocodeResult:
        """Resolve one destination query without choosing among ambiguous matches."""
        ...
