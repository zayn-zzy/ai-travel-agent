"""Shared, provider-neutral values for external data contracts."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

ProviderIdentifier = Annotated[
    str,
    Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]{0,63}$"),
]
LocaleCode = Annotated[
    str,
    Field(min_length=2, max_length=35, pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"),
]
RegionCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
CurrencyCode = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class ProviderDTO(BaseModel):
    """Strict immutable base for values crossing a provider boundary."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
        validate_default=True,
    )


class ProviderService(str, Enum):
    """Stable external capability names used by errors and telemetry."""

    PLACES = "places"
    WEATHER = "weather"
    GEOCODING = "geocoding"
    ROUTING = "routing"
    CURRENCY = "currency"


class GeoPoint(ProviderDTO):
    """A WGS84 coordinate expressed in decimal degrees."""

    latitude: Annotated[float, Field(strict=True, ge=-90, le=90)]
    longitude: Annotated[float, Field(strict=True, ge=-180, le=180)]


class GeoCircle(ProviderDTO):
    """A bounded geographic bias, never an implicit hard filter."""

    center: GeoPoint
    radius_meters: Annotated[int, Field(strict=True, ge=1, le=50_000)]


class ProviderReference(ProviderDTO):
    """An opaque external identifier paired with its issuing provider."""

    provider_id: ProviderIdentifier
    external_id: Annotated[str, Field(min_length=1, max_length=512)]


class Attribution(ProviderDTO):
    """Plain-text attribution that can be rendered without trusting provider HTML."""

    text: Annotated[str, Field(min_length=1, max_length=500)]
    url: HttpUrl | None = None


class SourceMetadata(ProviderDTO):
    """Freshness and attribution metadata attached to external facts."""

    provider_id: ProviderIdentifier
    retrieved_at: AwareDatetime
    expires_at: AwareDatetime
    source_url: HttpUrl | None = None
    attributions: Annotated[tuple[Attribution, ...], Field(max_length=20)] = ()

    @field_validator("retrieved_at", "expires_at")
    @classmethod
    def require_utc(cls, value: datetime) -> datetime:
        """Keep all provider timestamps on the application's UTC timeline."""
        if value.utcoffset() != timedelta(0):
            raise ValueError("provider timestamps must use UTC")
        return value

    @model_validator(mode="after")
    def validate_freshness_window(self) -> SourceMetadata:
        """External facts must always carry a finite, future expiry boundary."""
        if self.expires_at <= self.retrieved_at:
            raise ValueError("expires_at must be later than retrieved_at")
        return self
