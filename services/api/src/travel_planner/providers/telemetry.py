"""Low-cardinality observation boundary shared by provider adapters."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Final, Protocol

if TYPE_CHECKING:
    from travel_planner.providers.contracts import ProviderService


class ProviderOperation(str, Enum):
    """Code-owned provider operations permitted in metric labels."""

    GEOCODE = "geocode"
    AUTOCOMPLETE_PLACES = "autocomplete_places"
    SEARCH_PLACES = "search_places"
    GET_PLACE_DETAILS = "get_place_details"
    GET_WEATHER_FORECAST = "get_weather_forecast"
    GET_WEATHER_CLIMATE = "get_weather_climate"
    COMPUTE_ROUTE_MATRIX = "compute_route_matrix"


class ProviderCallOutcome(str, Enum):
    """Bounded outbound-call outcomes, including normalized error kinds."""

    SUCCESS = "success"
    INVALID_REQUEST = "invalid_request"
    AUTHENTICATION = "authentication"
    PERMISSION_DENIED = "permission_denied"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"
    INVALID_RESPONSE = "invalid_response"
    INTERNAL_ERROR = "internal_error"


class ProviderCacheOutcome(str, Enum):
    """Bounded shared-cache events without keys or destination labels."""

    BYPASSED = "bypassed"
    HIT = "hit"
    MISS = "miss"
    STALE = "stale"
    WRITE_SKIPPED = "write_skipped"
    WRITE_SUCCESS = "write_success"
    ERROR = "error"


class ProviderRateLimitOutcome(str, Enum):
    """Bounded local admission outcomes."""

    ALLOWED = "allowed"
    REJECTED = "rejected"
    ERROR = "error"


class ProviderTelemetry(Protocol):
    """Synchronous, non-blocking observer used inside async adapters."""

    def record_provider_call(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderCallOutcome,
        duration_seconds: float,
    ) -> None:
        """Record one completed outbound call."""
        ...

    def record_provider_cache(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderCacheOutcome,
    ) -> None:
        """Record one cache event."""
        ...

    def record_provider_rate_limit(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderRateLimitOutcome,
    ) -> None:
        """Record one local admission event."""
        ...


class NoopProviderTelemetry:
    """Default observer for runtimes that do not expose metrics."""

    def record_provider_call(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderCallOutcome,
        duration_seconds: float,
    ) -> None:
        pass

    def record_provider_cache(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderCacheOutcome,
    ) -> None:
        pass

    def record_provider_rate_limit(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderRateLimitOutcome,
    ) -> None:
        pass


NOOP_PROVIDER_TELEMETRY: Final[ProviderTelemetry] = NoopProviderTelemetry()

__all__ = [
    "NOOP_PROVIDER_TELEMETRY",
    "NoopProviderTelemetry",
    "ProviderCacheOutcome",
    "ProviderCallOutcome",
    "ProviderOperation",
    "ProviderRateLimitOutcome",
    "ProviderTelemetry",
]
