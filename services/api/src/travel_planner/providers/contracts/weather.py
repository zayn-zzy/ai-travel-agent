"""Provider-neutral daily weather and climate contracts."""

from __future__ import annotations

from datetime import date  # noqa: TC003 - Pydantic resolves the annotation at runtime
from enum import Enum
from typing import Annotated, Protocol, runtime_checkable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from travel_planner.providers.contracts.common import GeoPoint, ProviderDTO, SourceMetadata

MAX_WEATHER_DAYS = 31


class WeatherDataKind(str, Enum):
    """Provenance class of weather data shown to users."""

    FORECAST = "forecast"
    CLIMATE_NORMAL = "climate_normal"
    UNAVAILABLE = "unavailable"


class WeatherUnavailableReason(str, Enum):
    """Expected reasons for returning no weather facts."""

    OUTSIDE_SUPPORTED_WINDOW = "outside_supported_window"
    NO_COVERAGE = "no_coverage"


class WeatherCondition(str, Enum):
    """Coarse conditions shared across providers and useful to planning."""

    CLEAR = "clear"
    PARTLY_CLOUDY = "partly_cloudy"
    CLOUDY = "cloudy"
    RAIN = "rain"
    SNOW = "snow"
    THUNDERSTORM = "thunderstorm"
    FOG = "fog"
    WIND = "wind"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class WeatherRequest(ProviderDTO):
    """Request daily weather for destination-local calendar dates."""

    location: GeoPoint
    start_date: date
    end_date: date
    timezone: Annotated[str, Field(min_length=1, max_length=64)]

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA identifier") from None
        return value

    @model_validator(mode="after")
    def validate_date_window(self) -> WeatherRequest:
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days >= MAX_WEATHER_DAYS:
            raise ValueError(f"weather window cannot exceed {MAX_WEATHER_DAYS} days")
        return self


class DailyWeather(ProviderDTO):
    """Normalized weather facts for one local date using fixed SI-derived units."""

    local_date: date
    condition: WeatherCondition
    temperature_min_celsius: Annotated[float, Field(strict=True, ge=-100, le=70)]
    temperature_max_celsius: Annotated[float, Field(strict=True, ge=-100, le=70)]
    precipitation_probability_percent: Annotated[float, Field(strict=True, ge=0, le=100)] | None = (
        None
    )
    precipitation_millimeters: (
        Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)] | None
    ) = None
    wind_speed_kph: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)] | None = None
    summary: Annotated[str, Field(min_length=1, max_length=500)] | None = None

    @model_validator(mode="after")
    def validate_temperature_range(self) -> DailyWeather:
        if self.temperature_min_celsius > self.temperature_max_celsius:
            raise ValueError("minimum temperature cannot exceed maximum temperature")
        return self


class WeatherResult(ProviderDTO):
    """A forecast, a clearly labelled climate fallback, or explicit unavailability."""

    kind: WeatherDataKind
    days: Annotated[tuple[DailyWeather, ...], Field(max_length=MAX_WEATHER_DAYS)] = ()
    source: SourceMetadata | None = None
    unavailable_reason: WeatherUnavailableReason | None = None

    @model_validator(mode="after")
    def validate_kind_payload(self) -> WeatherResult:
        if self.kind is WeatherDataKind.UNAVAILABLE:
            if self.days or self.unavailable_reason is None:
                raise ValueError("unavailable weather requires no days and a reason")
            if (
                self.unavailable_reason is WeatherUnavailableReason.NO_COVERAGE
                and self.source is None
            ):
                raise ValueError("no-coverage weather requires result source metadata")
            if (
                self.unavailable_reason is WeatherUnavailableReason.OUTSIDE_SUPPORTED_WINDOW
                and self.source is not None
            ):
                raise ValueError("locally rejected weather cannot include provider source")
            return self

        if not self.days or self.source is None or self.unavailable_reason is not None:
            raise ValueError(
                "available weather requires days and source without an unavailable_reason",
            )
        dates = [day.local_date for day in self.days]
        if dates != sorted(set(dates)):
            raise ValueError("weather days must be unique and ordered by local_date")
        return self


@runtime_checkable
class WeatherProvider(Protocol):
    """Port implemented by forecast and climate-normal adapters."""

    async def get_weather(self, request: WeatherRequest) -> WeatherResult:
        """Return labelled daily data or an explicit unavailable outcome."""
        ...
