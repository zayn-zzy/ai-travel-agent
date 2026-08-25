"""Contract tests for provider-neutral DTOs, failures, and Protocol ports."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import cast
from uuid import UUID

import pytest
from pydantic import ValidationError

from travel_planner.providers.contracts import (
    CurrencyProvider,
    DailyWeather,
    ExchangeRate,
    ExchangeRateRequest,
    GeoCircle,
    GeocodeCandidate,
    GeocodeContentLevel,
    GeocodeGranularity,
    GeocodeRequest,
    GeocodeResult,
    GeocodeStatus,
    GeocodeTextOrigin,
    GeocodingProvider,
    GeoPoint,
    OpeningPeriod,
    PlaceAutocompleteRequest,
    PlaceAutocompleteResult,
    PlaceCategory,
    PlaceDetails,
    PlaceDetailsRequest,
    PlaceDetailsResult,
    PlaceDetailsStatus,
    PlaceSearchRequest,
    PlaceSearchResult,
    PlacesProvider,
    PlaceSuggestion,
    PlaceSummary,
    ProviderError,
    ProviderErrorKind,
    ProviderReference,
    ProviderService,
    RouteElementStatus,
    RouteMatrixElement,
    RouteMatrixRequest,
    RouteMatrixResult,
    RouteWaypoint,
    RoutingCapabilities,
    RoutingProvider,
    SourceMetadata,
    TravelMode,
    WeatherCondition,
    WeatherDataKind,
    WeatherProvider,
    WeatherRequest,
    WeatherResult,
    WeatherUnavailableReason,
)

NOW = datetime(2026, 8, 24, 8, 0, tzinfo=timezone.utc)
AUTOCOMPLETE_SESSION_ID = UUID("3f3056dc-f5a1-4bd9-9c9c-ad84fe864fac")


def make_source(provider_id: str = "neutral_maps") -> SourceMetadata:
    """Build deterministic freshness metadata for normalized facts."""
    return SourceMetadata(
        provider_id=provider_id,
        retrieved_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )


def make_reference(
    external_id: str = "place-1",
    *,
    provider_id: str = "neutral_maps",
) -> ProviderReference:
    """Build one opaque provider reference."""
    return ProviderReference(provider_id=provider_id, external_id=external_id)


def make_place(
    external_id: str = "place-1",
    *,
    provider_id: str = "neutral_maps",
) -> PlaceSummary:
    """Build one minimal normalized place."""
    return PlaceSummary(
        reference=make_reference(external_id, provider_id=provider_id),
        name_display="京都站",
        name_local="京都駅",
        formatted_address="京都府京都市",
        location=GeoPoint(latitude=34.9858, longitude=135.7588),
        categories=(PlaceCategory.TRANSPORT,),
        source=make_source(provider_id),
    )


def make_geocode_candidate(external_id: str) -> GeocodeCandidate:
    """Build one deterministic normalized geocoding candidate."""
    return GeocodeCandidate(
        reference=make_reference(external_id),
        name_display="京都市",
        name_local="京都市",
        formatted_address="日本京都府京都市",
        location=GeoPoint(latitude=35.0116, longitude=135.7681),
        timezone="Asia/Tokyo",
        granularity=GeocodeGranularity.CITY,
        country_code="JP",
        confidence=Decimal("0.95"),
        source=make_source(),
    )


def make_daily_weather(local_date: date = date(2026, 10, 10)) -> DailyWeather:
    """Build one normalized daily forecast."""
    return DailyWeather(
        local_date=local_date,
        condition=WeatherCondition.PARTLY_CLOUDY,
        temperature_min_celsius=14.5,
        temperature_max_celsius=23.0,
        precipitation_probability_percent=20.0,
        precipitation_millimeters=0.0,
        wind_speed_kph=12.5,
    )


def make_route_element() -> RouteMatrixElement:
    """Build one reachable matrix element."""
    return RouteMatrixElement(
        origin_id="origin",
        destination_id="destination",
        status=RouteElementStatus.ROUTE_FOUND,
        distance_meters=1_200,
        duration_seconds=900,
    )


def test_common_dtos_are_strict_frozen_and_reject_extra_fields() -> None:
    """Adapters cannot attach mutable SDK payloads to standard DTOs."""
    point = GeoPoint(latitude=35.0, longitude=135.0)

    with pytest.raises(ValidationError, match="frozen"):
        point.__setattr__("latitude", 36.0)
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        GeoPoint.model_validate(
            {"latitude": 35.0, "longitude": 135.0, "provider_payload": {}},
        )
    with pytest.raises(ValidationError):
        GeoPoint.model_validate({"latitude": "35.0", "longitude": 135.0})


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (91.0, 0.0),
        (-91.0, 0.0),
        (0.0, 181.0),
        (0.0, -181.0),
        (float("nan"), 0.0),
        (0.0, float("inf")),
    ],
)
def test_geo_point_rejects_invalid_coordinates(latitude: float, longitude: float) -> None:
    """Coordinate DTOs accept only finite WGS84 ranges."""
    with pytest.raises(ValidationError):
        GeoPoint(latitude=latitude, longitude=longitude)


def test_source_metadata_requires_utc_and_a_future_expiry() -> None:
    """Every external fact carries a deterministic UTC freshness window."""
    with pytest.raises(ValidationError, match="later"):
        SourceMetadata(provider_id="neutral_maps", retrieved_at=NOW, expires_at=NOW)
    with pytest.raises(ValidationError, match="UTC"):
        SourceMetadata(
            provider_id="neutral_maps",
            retrieved_at=NOW.astimezone(timezone(timedelta(hours=9))),
            expires_at=NOW.astimezone(timezone(timedelta(hours=9))) + timedelta(hours=1),
        )
    with pytest.raises(ValidationError):
        SourceMetadata(
            provider_id="neutral_maps",
            retrieved_at=datetime(2026, 8, 24, 8, 0),
            expires_at=datetime(2026, 8, 24, 9, 0),
        )


def test_places_contract_normalizes_references_categories_and_hours() -> None:
    """Place DTOs reject duplicates, mixed providers, and invalid weekly periods."""
    request = PlaceSearchRequest(
        query="京都 寺院",
        location_bias=GeoCircle(
            center=GeoPoint(latitude=35.0116, longitude=135.7681),
            radius_meters=5_000,
        ),
        categories=(PlaceCategory.CULTURE,),
        limit=10,
    )
    assert request.region_code == "JP"

    nearby_request = PlaceSearchRequest(
        location_bias=request.location_bias,
        categories=(PlaceCategory.FOOD,),
    )
    assert nearby_request.query is None

    with pytest.raises(ValidationError, match="unique"):
        PlaceSearchRequest(
            query="寺院",
            categories=(PlaceCategory.CULTURE, PlaceCategory.CULTURE),
        )
    with pytest.raises(ValidationError, match="query or categories"):
        PlaceSearchRequest()
    with pytest.raises(ValidationError, match="location bias"):
        PlaceSearchRequest(categories=(PlaceCategory.FOOD,))
    with pytest.raises(ValidationError, match="zero length"):
        OpeningPeriod(
            opens_day=0,
            opens_at=time(9),
            closes_day=0,
            closes_at=time(9),
        )
    with pytest.raises(ValidationError, match="must match"):
        PlaceSummary(
            reference=make_reference(),
            name_display="京都站",
            location=GeoPoint(latitude=35.0, longitude=135.0),
            categories=(PlaceCategory.TRANSPORT,),
            source=make_source("different_source"),
        )
    with pytest.raises(ValidationError, match="unique"):
        PlaceSearchResult(items=(make_place(), make_place()), source=make_source())
    with pytest.raises(ValidationError, match="result source provider must match"):
        PlaceSearchResult(
            items=(make_place(),),
            source=make_source("different_source"),
        )


def test_place_autocomplete_has_a_neutral_session_and_lightweight_results() -> None:
    """Autocomplete can control billing sessions without exposing an SDK token type."""
    request = PlaceAutocompleteRequest(
        input_text="京都",
        session_id=AUTOCOMPLETE_SESSION_ID,
    )
    suggestion = PlaceSuggestion(
        reference=make_reference(),
        name_display="京都站",
        secondary_text="京都府京都市",
        categories=(PlaceCategory.TRANSPORT,),
        source=make_source(),
    )
    result = PlaceAutocompleteResult(items=(suggestion,), source=make_source())
    assert request.session_id == AUTOCOMPLETE_SESSION_ID
    assert result.items == (suggestion,)

    with pytest.raises(ValidationError, match="source provider must match"):
        PlaceAutocompleteResult(
            items=(suggestion,),
            source=make_source("different_source"),
        )


def test_place_details_use_normalized_values_not_provider_enums() -> None:
    """Details expose IANA timezones, Decimal ratings, and local opening periods."""
    place = make_place()
    details = PlaceDetails(
        **place.model_dump(),
        timezone="Asia/Tokyo",
        regular_opening_hours=(
            OpeningPeriod(
                opens_day=0,
                opens_at=time(9),
                closes_day=0,
                closes_at=time(17),
            ),
        ),
        rating=Decimal("4.50"),
        review_count=120,
    )
    assert details.rating == Decimal("4.50")
    assert PlaceDetails(**place.model_dump()).regular_opening_hours is None
    assert (
        PlaceDetails(
            **place.model_dump(),
            regular_opening_hours=(),
        ).regular_opening_hours
        == ()
    )

    found = PlaceDetailsResult(
        status=PlaceDetailsStatus.FOUND,
        reference=details.reference,
        place=details,
        source=details.source,
    )
    missing = PlaceDetailsResult(
        status=PlaceDetailsStatus.NOT_FOUND,
        reference=make_reference("removed-place"),
        source=make_source(),
    )
    details_request = PlaceDetailsRequest(
        reference=details.reference,
        autocomplete_session_id=AUTOCOMPLETE_SESSION_ID,
    )
    assert found.place is details
    assert missing.place is None
    assert details_request.autocomplete_session_id == AUTOCOMPLETE_SESSION_ID

    with pytest.raises(ValidationError, match="IANA"):
        PlaceDetails(**place.model_dump(), timezone="Japan/Tokyo")
    with pytest.raises(ValidationError):
        PlaceDetails.model_validate({**place.model_dump(), "rating": 4.5})
    with pytest.raises(ValidationError, match="cannot contain"):
        PlaceDetailsResult(
            status=PlaceDetailsStatus.NOT_FOUND,
            reference=details.reference,
            place=details,
            source=details.source,
        )


@pytest.mark.parametrize(
    ("status", "candidate_ids"),
    [
        (GeocodeStatus.MATCHED, ("city-1",)),
        (GeocodeStatus.AMBIGUOUS, ("city-1", "city-2")),
        (GeocodeStatus.NO_RESULT, ()),
    ],
)
def test_geocoding_result_encodes_expected_resolution_states(
    status: GeocodeStatus,
    candidate_ids: tuple[str, ...],
) -> None:
    """No result and ambiguity are data outcomes, not opaque exceptions."""
    candidates = tuple(make_geocode_candidate(candidate_id) for candidate_id in candidate_ids)
    result = GeocodeResult(status=status, candidates=candidates, source=make_source())
    assert result.status is status


def test_geocoding_result_source_matches_every_candidate() -> None:
    """A result cannot combine candidates and freshness from different providers."""
    with pytest.raises(ValidationError, match="result source provider must match"):
        GeocodeResult(
            status=GeocodeStatus.MATCHED,
            candidates=(make_geocode_candidate("city-1"),),
            source=make_source("different_source"),
        )


def test_geocoding_request_preserves_room_for_ambiguity() -> None:
    """A caller cannot request one candidate and erase an ambiguous outcome."""
    assert GeocodeRequest(query="京都").accept_coordinates_only is False
    with pytest.raises(ValidationError):
        GeocodeRequest(query="京都", max_results=1)


def test_coordinate_only_geocode_candidate_marks_user_text_and_missing_details() -> None:
    """A licensed coordinate cache hit cannot masquerade as full provider text."""
    candidate = GeocodeCandidate(
        reference=make_reference("city-1"),
        name_display="用户输入的京都",
        formatted_address=None,
        location=GeoPoint(latitude=35.0116, longitude=135.7681),
        granularity=GeocodeGranularity.UNKNOWN,
        content_level=GeocodeContentLevel.COORDINATES_ONLY,
        text_origin=GeocodeTextOrigin.USER_INPUT,
        source=make_source(),
    )

    assert candidate.formatted_address is None
    assert candidate.content_level is GeocodeContentLevel.COORDINATES_ONLY
    assert candidate.text_origin is GeocodeTextOrigin.USER_INPUT

    for invalid_update in (
        {"formatted_address": "供应商地址"},
        {"granularity": GeocodeGranularity.CITY},
        {"partial_match": True},
        {"country_code": "JP"},
        {"text_origin": GeocodeTextOrigin.PROVIDER},
    ):
        with pytest.raises(ValidationError):
            GeocodeCandidate.model_validate({**candidate.model_dump(), **invalid_update})


@pytest.mark.parametrize(
    ("status", "candidate_ids"),
    [
        (GeocodeStatus.MATCHED, ()),
        (GeocodeStatus.MATCHED, ("one", "two")),
        (GeocodeStatus.AMBIGUOUS, ("one",)),
        (GeocodeStatus.NO_RESULT, ("one",)),
    ],
)
def test_geocoding_result_rejects_inconsistent_states(
    status: GeocodeStatus,
    candidate_ids: tuple[str, ...],
) -> None:
    """Consumers can branch on status without reinterpreting candidate counts."""
    with pytest.raises(ValidationError):
        GeocodeResult(
            status=status,
            candidates=tuple(make_geocode_candidate(value) for value in candidate_ids),
            source=make_source(),
        )


def test_weather_contract_distinguishes_forecast_climate_and_unavailable() -> None:
    """Weather fallbacks cannot masquerade as forecasts or fabricate empty data."""
    forecast = WeatherResult(
        kind=WeatherDataKind.FORECAST,
        days=(make_daily_weather(),),
        source=make_source("neutral_weather"),
    )
    climate = WeatherResult(
        kind=WeatherDataKind.CLIMATE_NORMAL,
        days=(make_daily_weather(),),
        source=make_source("neutral_weather"),
    )
    unavailable = WeatherResult(
        kind=WeatherDataKind.UNAVAILABLE,
        unavailable_reason=WeatherUnavailableReason.OUTSIDE_SUPPORTED_WINDOW,
    )
    assert forecast.kind is WeatherDataKind.FORECAST
    assert climate.kind is WeatherDataKind.CLIMATE_NORMAL
    assert unavailable.days == ()

    with pytest.raises(ValidationError):
        WeatherResult(kind=WeatherDataKind.FORECAST)
    with pytest.raises(ValidationError):
        WeatherResult(
            kind=WeatherDataKind.UNAVAILABLE,
            days=(make_daily_weather(),),
            source=make_source("neutral_weather"),
            unavailable_reason=WeatherUnavailableReason.NO_COVERAGE,
        )
    with pytest.raises(ValidationError, match="source metadata"):
        WeatherResult(
            kind=WeatherDataKind.UNAVAILABLE,
            unavailable_reason=WeatherUnavailableReason.NO_COVERAGE,
        )
    with pytest.raises(ValidationError, match="cannot include provider source"):
        WeatherResult(
            kind=WeatherDataKind.UNAVAILABLE,
            source=make_source("neutral_weather"),
            unavailable_reason=WeatherUnavailableReason.OUTSIDE_SUPPORTED_WINDOW,
        )


def test_weather_request_and_days_enforce_date_and_value_bounds() -> None:
    """Weather requests share the 31-day product guardrail and ordered dates."""
    request = WeatherRequest(
        location=GeoPoint(latitude=35.0, longitude=135.0),
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 31),
        timezone="Asia/Tokyo",
    )
    assert request.timezone == "Asia/Tokyo"

    with pytest.raises(ValidationError, match="31"):
        WeatherRequest(
            location=request.location,
            start_date=date(2026, 10, 1),
            end_date=date(2026, 11, 1),
            timezone="Asia/Tokyo",
        )
    with pytest.raises(ValidationError, match="minimum"):
        DailyWeather(
            local_date=date(2026, 10, 10),
            condition=WeatherCondition.CLEAR,
            temperature_min_celsius=25.0,
            temperature_max_celsius=20.0,
        )
    with pytest.raises(ValidationError, match="ordered"):
        WeatherResult(
            kind=WeatherDataKind.FORECAST,
            days=(
                make_daily_weather(date(2026, 10, 11)),
                make_daily_weather(date(2026, 10, 10)),
            ),
            source=make_source("neutral_weather"),
        )


@pytest.mark.parametrize("field_name", ["precipitation_millimeters", "wind_speed_kph"])
@pytest.mark.parametrize("invalid_value", [float("inf"), float("-inf"), float("nan")])
def test_daily_weather_rejects_non_finite_measurements(
    field_name: str,
    invalid_value: float,
) -> None:
    """Provider measurements cannot silently serialize non-finite values as null."""
    payload = make_daily_weather().model_dump()
    payload[field_name] = invalid_value

    with pytest.raises(ValidationError, match="finite number"):
        DailyWeather.model_validate(payload)


def test_route_matrix_contract_encodes_capabilities_and_degraded_pairs() -> None:
    """Routing uses caller IDs and explicit no-route/unavailable cell states."""
    capabilities = RoutingCapabilities(
        supported_modes=(TravelMode.WALKING, TravelMode.TRANSIT),
        max_origins=10,
        max_destinations=10,
        max_elements=100,
        supports_departure_time=True,
    )
    assert TravelMode.TRANSIT in capabilities.supported_modes

    with pytest.raises(ValidationError):
        RoutingCapabilities(
            supported_modes=(TravelMode.WALKING,),
            max_origins=11,
            max_destinations=10,
            max_elements=100,
            supports_departure_time=False,
        )

    no_route = RouteMatrixElement(
        origin_id="origin",
        destination_id="destination",
        status=RouteElementStatus.NO_ROUTE,
    )
    assert no_route.distance_meters is None
    with pytest.raises(ValidationError, match="cannot include"):
        RouteMatrixElement(
            origin_id="origin",
            destination_id="destination",
            status=RouteElementStatus.UNAVAILABLE,
            duration_seconds=60,
        )


def test_route_matrix_requires_unique_waypoints_and_a_complete_cartesian_result() -> None:
    """Adapters cannot silently omit, duplicate, or invent matrix pairs."""
    origin = RouteWaypoint(
        waypoint_id="origin",
        location=GeoPoint(latitude=35.0, longitude=135.0),
    )
    destination = RouteWaypoint(
        waypoint_id="destination",
        location=GeoPoint(latitude=35.1, longitude=135.1),
    )
    request = RouteMatrixRequest(
        origins=(origin,),
        destinations=(destination,),
        mode=TravelMode.WALKING,
        departure_at=NOW,
    )
    result = RouteMatrixResult(
        mode=request.mode,
        origin_ids=(origin.waypoint_id,),
        destination_ids=(destination.waypoint_id,),
        elements=(make_route_element(),),
        source=make_source("neutral_routes"),
    )
    assert result.elements[0].duration_seconds == 900

    with pytest.raises(ValidationError, match="unique"):
        RouteMatrixRequest(
            origins=(origin, origin),
            destinations=(destination,),
            mode=TravelMode.WALKING,
        )
    with pytest.raises(ValidationError, match="every declared"):
        RouteMatrixResult(
            mode=TravelMode.WALKING,
            origin_ids=("origin",),
            destination_ids=("destination", "other"),
            elements=(make_route_element(),),
            source=make_source("neutral_routes"),
        )


def test_currency_contract_uses_directed_positive_decimal_rates() -> None:
    """Exchange rates never use float money or an ambiguous conversion direction."""
    request = ExchangeRateRequest(base_currency="JPY", quote_currency="CNY")
    rate = ExchangeRate(
        base_currency=request.base_currency,
        quote_currency=request.quote_currency,
        rate=Decimal("0.048123456789"),
        effective_at=NOW,
        source=make_source("neutral_currency"),
    )
    assert Decimal("100") * rate.rate == Decimal("4.812345678900")

    with pytest.raises(ValidationError):
        ExchangeRateRequest(base_currency="jpy", quote_currency="CNY")
    with pytest.raises(ValidationError, match="must differ"):
        ExchangeRateRequest(base_currency="JPY", quote_currency="JPY")
    with pytest.raises(ValidationError):
        ExchangeRate.model_validate(
            {
                **rate.model_dump(),
                "rate": 0.048,
            },
        )


@pytest.mark.parametrize(
    "kind",
    [
        ProviderErrorKind.RATE_LIMITED,
        ProviderErrorKind.TIMEOUT,
        ProviderErrorKind.UNAVAILABLE,
    ],
)
def test_transient_provider_errors_are_retryable(kind: ProviderErrorKind) -> None:
    """Retry decisions are centralized rather than supplied by each adapter."""
    error = ProviderError(
        service=ProviderService.PLACES,
        operation="search_places",
        kind=kind,
        retry_after_seconds=30,
    )
    assert error.retryable is True
    assert error.retry_after_seconds == 30


@pytest.mark.parametrize(
    "kind",
    [
        ProviderErrorKind.INVALID_REQUEST,
        ProviderErrorKind.AUTHENTICATION,
        ProviderErrorKind.PERMISSION_DENIED,
        ProviderErrorKind.QUOTA_EXHAUSTED,
        ProviderErrorKind.UNSUPPORTED,
        ProviderErrorKind.INVALID_RESPONSE,
    ],
)
def test_non_transient_provider_errors_are_not_retryable(kind: ProviderErrorKind) -> None:
    """Configuration, input, quota, and contract failures never loop automatically."""
    error = ProviderError(
        service=ProviderService.WEATHER,
        operation="get_weather",
        kind=kind,
    )
    assert error.retryable is False
    with pytest.raises(ValueError, match="retryable"):
        ProviderError(
            service=ProviderService.WEATHER,
            operation="get_weather",
            kind=kind,
            retry_after_seconds=30,
        )


def test_provider_error_message_is_stable_and_sanitized() -> None:
    """The contract offers no field for raw bodies, URLs, keys, or SDK exceptions."""
    error = ProviderError(
        service=ProviderService.GEOCODING,
        operation="geocode",
        kind=ProviderErrorKind.INVALID_RESPONSE,
    )
    assert str(error) == "geocoding provider operation failed: invalid_response"
    assert vars(error) == {
        "kind": ProviderErrorKind.INVALID_RESPONSE,
        "operation": "geocode",
        "retry_after_seconds": None,
        "service": ProviderService.GEOCODING,
    }
    with pytest.raises(ValueError, match="snake_case"):
        ProviderError(
            service=ProviderService.GEOCODING,
            operation="Geocode URL",
            kind=ProviderErrorKind.INVALID_RESPONSE,
        )
    with pytest.raises(TypeError, match="integer"):
        ProviderError(
            service=ProviderService.GEOCODING,
            operation="geocode",
            kind=ProviderErrorKind.TIMEOUT,
            retry_after_seconds=True,
        )
    with pytest.raises(TypeError, match="integer"):
        ProviderError(
            service=ProviderService.GEOCODING,
            operation="geocode",
            kind=ProviderErrorKind.TIMEOUT,
            retry_after_seconds=cast("int", 1.5),
        )


class FakePlacesProvider:
    """Structurally valid place adapter without inheriting the Protocol."""

    async def autocomplete_places(
        self,
        request: PlaceAutocompleteRequest,
    ) -> PlaceAutocompleteResult:
        assert request.input_text
        return PlaceAutocompleteResult(items=(), source=make_source())

    async def search_places(self, request: PlaceSearchRequest) -> PlaceSearchResult:
        assert request.query or request.categories
        return PlaceSearchResult(items=(), source=make_source())

    async def get_place_details(self, request: PlaceDetailsRequest) -> PlaceDetailsResult:
        assert request.reference.external_id
        return PlaceDetailsResult(
            status=PlaceDetailsStatus.NOT_FOUND,
            reference=request.reference,
            source=make_source(request.reference.provider_id),
        )


class FakeWeatherProvider:
    """Structurally valid weather adapter."""

    async def get_weather(self, request: WeatherRequest) -> WeatherResult:
        assert request.start_date <= request.end_date
        return WeatherResult(
            kind=WeatherDataKind.UNAVAILABLE,
            source=make_source("neutral_weather"),
            unavailable_reason=WeatherUnavailableReason.NO_COVERAGE,
        )


class FakeGeocodingProvider:
    """Structurally valid geocoding adapter."""

    async def geocode(self, request: GeocodeRequest) -> GeocodeResult:
        assert request.query
        return GeocodeResult(
            status=GeocodeStatus.NO_RESULT,
            source=make_source(),
        )


class FakeRoutingProvider:
    """Structurally valid routing adapter."""

    async def get_capabilities(self) -> RoutingCapabilities:
        return RoutingCapabilities(
            supported_modes=(TravelMode.WALKING,),
            max_origins=10,
            max_destinations=10,
            max_elements=100,
            supports_departure_time=True,
        )

    async def compute_route_matrix(self, request: RouteMatrixRequest) -> RouteMatrixResult:
        assert request.mode is TravelMode.WALKING
        return RouteMatrixResult(
            mode=request.mode,
            origin_ids=tuple(waypoint.waypoint_id for waypoint in request.origins),
            destination_ids=tuple(waypoint.waypoint_id for waypoint in request.destinations),
            elements=(make_route_element(),),
            source=make_source("neutral_routes"),
        )


class FakeCurrencyProvider:
    """Structurally valid currency adapter."""

    async def get_exchange_rate(self, request: ExchangeRateRequest) -> ExchangeRate:
        return ExchangeRate(
            base_currency=request.base_currency,
            quote_currency=request.quote_currency,
            rate=Decimal("0.05"),
            effective_at=NOW,
            source=make_source("neutral_currency"),
        )


def test_protocols_accept_typed_structural_fakes_and_async_calls() -> None:
    """All five ports are runtime-checkable while strict mypy checks their signatures."""

    async def exercise_contracts() -> None:
        places: PlacesProvider = FakePlacesProvider()
        weather: WeatherProvider = FakeWeatherProvider()
        geocoding: GeocodingProvider = FakeGeocodingProvider()
        routing: RoutingProvider = FakeRoutingProvider()
        currency: CurrencyProvider = FakeCurrencyProvider()

        assert isinstance(places, PlacesProvider)
        assert isinstance(weather, WeatherProvider)
        assert isinstance(geocoding, GeocodingProvider)
        assert isinstance(routing, RoutingProvider)
        assert isinstance(currency, CurrencyProvider)
        assert not isinstance(object(), PlacesProvider)

        assert (
            await places.autocomplete_places(
                PlaceAutocompleteRequest(
                    input_text="京都",
                    session_id=AUTOCOMPLETE_SESSION_ID,
                ),
            )
        ).items == ()
        assert (await places.search_places(PlaceSearchRequest(query="京都"))).items == ()
        assert (
            await places.get_place_details(
                PlaceDetailsRequest(reference=make_reference()),
            )
        ).status is PlaceDetailsStatus.NOT_FOUND
        assert (
            await weather.get_weather(
                WeatherRequest(
                    location=GeoPoint(latitude=35.0, longitude=135.0),
                    start_date=date(2026, 10, 10),
                    end_date=date(2026, 10, 10),
                    timezone="Asia/Tokyo",
                ),
            )
        ).kind is WeatherDataKind.UNAVAILABLE
        assert (
            await geocoding.geocode(GeocodeRequest(query="京都"))
        ).status is GeocodeStatus.NO_RESULT
        assert (await routing.get_capabilities()).max_elements == 100
        assert (
            await currency.get_exchange_rate(
                ExchangeRateRequest(base_currency="JPY", quote_currency="CNY"),
            )
        ).rate == Decimal("0.05")

    asyncio.run(exercise_contracts())
