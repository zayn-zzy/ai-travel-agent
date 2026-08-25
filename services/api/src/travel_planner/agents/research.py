"""Cited provider research with bounded retries, timeouts, and degradation."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypeVar

from travel_planner.agents.schemas import (
    AgentStage,
    AttributionSnapshot,
    CandidateSet,
    CitationSnapshot,
    DailyWeatherSnapshot,
    DegradationCode,
    DestinationSnapshot,
    GeoPointSnapshot,
    PlaceCandidate,
    PlaceInterest,
    TravelBrief,
    WeatherKind,
    WeatherSnapshot,
)
from travel_planner.providers.contracts import (
    GeoCircle,
    GeocodeRequest,
    GeocodeResult,
    GeocodeStatus,
    GeocodingProvider,
    GeoPoint,
    PlaceCategory,
    PlaceSearchRequest,
    PlaceSearchResult,
    PlacesProvider,
    ProviderError,
    SourceMetadata,
    WeatherDataKind,
    WeatherProvider,
    WeatherRequest,
    WeatherResult,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from travel_planner.agents.runtime import ExecutionBudget

ResultT = TypeVar("ResultT")


@dataclass(frozen=True, slots=True)
class ResearchProviders:
    """Provider ports required by T306; adapters remain outside this module."""

    geocoding: GeocodingProvider
    places: PlacesProvider
    weather: WeatherProvider


class ResearchNeedsInput(RuntimeError):
    """A provider returned a normal ambiguity that only the user can resolve."""

    def __init__(self, questions: tuple[str, ...]) -> None:
        super().__init__("research requires user input")
        self.questions = questions


class ResearchFailureCode(str):
    """Safe internal classifications mapped by the orchestrator."""

    DESTINATION_NOT_FOUND = "destination_not_found"
    GEOCODING_UNAVAILABLE = "geocoding_unavailable"
    NO_CANDIDATES = "no_candidates"


class ResearchFailure(RuntimeError):
    """A safe terminal research failure without provider response content."""

    def __init__(self, code: str) -> None:
        super().__init__(f"research failed: {code}")
        self.code = code


class ResearchWorkflow:
    """Geocode once, then concurrently collect place and weather facts."""

    def __init__(
        self,
        providers: ResearchProviders,
        budget: ExecutionBudget,
    ) -> None:
        self._providers = providers
        self._budget = budget

    async def research(self, brief: TravelBrief) -> CandidateSet:
        """Return only provider-backed facts plus explicit unavailable states."""
        geocode = await self._resolve_destination(brief)
        candidate = geocode.candidates[0]
        location_bias = GeoCircle(center=candidate.location, radius_meters=25_000)

        place_tasks = [
            asyncio.create_task(
                self._safe_place_search(
                    PlaceSearchRequest(
                        query=intent.query,
                        locale=brief.locale,
                        region_code=brief.region_code,
                        location_bias=location_bias,
                        categories=tuple(
                            PlaceCategory(category.value) for category in intent.categories
                        ),
                        limit=20,
                    )
                )
            )
            for intent in brief.search_intents
        ]
        weather_task = asyncio.create_task(
            self._safe_weather(
                WeatherRequest(
                    location=candidate.location,
                    start_date=brief.start_date,
                    end_date=brief.end_date,
                    timezone=brief.timezone,
                )
            )
        )
        all_tasks = (*place_tasks, weather_task)
        try:
            await asyncio.gather(*all_tasks)
        except BaseException:
            for task in all_tasks:
                task.cancel()
            await asyncio.gather(*all_tasks, return_exceptions=True)
            raise
        place_results = [task.result() for task in place_tasks]
        weather_result = weather_task.result()

        citations: dict[str, CitationSnapshot] = {}
        destination_citation = citation_from_source(candidate.source, scopes=("destination",))
        citations[destination_citation.citation_id] = destination_citation
        destination = DestinationSnapshot(
            provider_place_id=_place_id(
                candidate.reference.provider_id,
                candidate.reference.external_id,
            ),
            name_display=candidate.name_display,
            formatted_address=candidate.formatted_address,
            location=_point(candidate.location),
            timezone=brief.timezone,
            citation_ids=(destination_citation.citation_id,),
        )

        warnings: set[DegradationCode] = set()
        successful_searches = [result for result in place_results if result is not None]
        if len(successful_searches) != len(place_results):
            warnings.add(DegradationCode.PLACE_SEARCH_UNAVAILABLE)
        places = _normalize_places(successful_searches, citations)
        if not places:
            raise ResearchFailure(ResearchFailureCode.NO_CANDIDATES)
        if any(place.opening_periods is None for place in places):
            warnings.add(DegradationCode.OPENING_HOURS_UNKNOWN)

        weather = _normalize_weather(weather_result, citations)
        if weather.kind is WeatherKind.UNAVAILABLE:
            if weather.unavailable_reason == "outside_supported_window":
                warnings.add(DegradationCode.WEATHER_OUTSIDE_WINDOW)
            else:
                warnings.add(DegradationCode.WEATHER_UNAVAILABLE)

        return CandidateSet(
            input_hash=brief.input_hash,
            destination=destination,
            places=places,
            weather=weather,
            citations=tuple(citations.values()),
            warnings=tuple(code for code in DegradationCode if code in warnings),
        )

    async def _resolve_destination(self, brief: TravelBrief) -> GeocodeResult:
        request = GeocodeRequest(
            query=brief.destination_query,
            locale=brief.locale,
            region_code=brief.region_code,
            accept_coordinates_only=False,
            max_results=5,
        )
        try:
            result = await self._with_retries(lambda: self._providers.geocoding.geocode(request))
        except (ProviderError, TimeoutError):
            raise ResearchFailure(ResearchFailureCode.GEOCODING_UNAVAILABLE) from None
        if result.status is GeocodeStatus.NO_RESULT:
            raise ResearchFailure(ResearchFailureCode.DESTINATION_NOT_FOUND)
        if result.status is GeocodeStatus.AMBIGUOUS:
            labels = tuple(
                _safe_candidate_label(candidate.name_display) for candidate in result.candidates[:3]
            )
            choices = "、".join(labels)
            question = f"目的地存在多个匹配, {choices}。请选择一个。"[:500]
            raise ResearchNeedsInput((question,))
        return result

    async def _safe_place_search(
        self,
        request: PlaceSearchRequest,
    ) -> PlaceSearchResult | None:
        try:
            return await self._with_retries(lambda: self._providers.places.search_places(request))
        except (ProviderError, TimeoutError):
            return None

    async def _safe_weather(self, request: WeatherRequest) -> WeatherResult | None:
        try:
            return await self._with_retries(lambda: self._providers.weather.get_weather(request))
        except (ProviderError, TimeoutError):
            return None

    async def _with_retries(
        self,
        operation: Callable[[], Awaitable[ResultT]],
    ) -> ResultT:
        last_error: ProviderError | TimeoutError | None = None
        for attempt in range(self._budget.config.agent_provider_max_attempts):
            try:
                return await self._budget.run_tool(AgentStage.RESEARCH, operation)
            except ProviderError as exc:
                last_error = exc
                if not exc.retryable:
                    raise
            except TimeoutError as exc:
                last_error = exc
            if attempt + 1 < self._budget.config.agent_provider_max_attempts:
                await asyncio.sleep(0)
        if last_error is None:  # pragma: no cover - attempts has a strict minimum of one
            raise RuntimeError("provider retry loop did not run")
        raise last_error


def _point(point: GeoPoint) -> GeoPointSnapshot:
    return GeoPointSnapshot(latitude=point.latitude, longitude=point.longitude)


def _safe_candidate_label(value: str) -> str:
    printable = "".join(character if character.isprintable() else " " for character in value)
    return " ".join(printable.split())[:80] or "未命名候选"


def _place_id(provider_id: str, external_id: str) -> str:
    return f"{provider_id}:{external_id}"


def citation_from_source(
    source: SourceMetadata,
    *,
    scopes: tuple[str, ...],
) -> CitationSnapshot:
    """Create a stable source snapshot without retaining raw provider payloads."""
    canonical = json.dumps(
        {
            "provider_id": source.provider_id,
            "retrieved_at": source.retrieved_at.isoformat(),
            "expires_at": source.expires_at.isoformat(),
            "source_url": str(source.source_url) if source.source_url is not None else None,
            "attributions": [
                {
                    "text": attribution.text,
                    "url": str(attribution.url) if attribution.url is not None else None,
                }
                for attribution in source.attributions
            ],
            "scopes": scopes,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    citation_id = f"src_{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:24]}"
    return CitationSnapshot(
        citation_id=citation_id,
        provider_id=source.provider_id,
        retrieved_at=source.retrieved_at,
        expires_at=source.expires_at,
        source_url=source.source_url,
        attributions=tuple(
            AttributionSnapshot(text=item.text, url=item.url) for item in source.attributions
        ),
        scopes=scopes,
    )


def _normalize_places(
    results: list[PlaceSearchResult],
    citations: dict[str, CitationSnapshot],
) -> tuple[PlaceCandidate, ...]:
    normalized: list[PlaceCandidate] = []
    seen: set[str] = set()
    for result in results:
        for item in result.items:
            place_id = _place_id(item.reference.provider_id, item.reference.external_id)
            if place_id in seen:
                continue
            seen.add(place_id)
            citation = citation_from_source(item.source, scopes=("place",))
            citations[citation.citation_id] = citation
            normalized.append(
                PlaceCandidate(
                    place_id=place_id,
                    name_display=item.name_display,
                    name_local=item.name_local,
                    formatted_address=item.formatted_address,
                    location=_point(item.location),
                    categories=tuple(PlaceInterest(category.value) for category in item.categories),
                    timezone=None,
                    opening_periods=None,
                    opening_hours_expires_at=None,
                    citation_ids=(citation.citation_id,),
                )
            )
            if len(normalized) == 20:
                return tuple(normalized)
    return tuple(normalized)


def _normalize_weather(
    result: WeatherResult | None,
    citations: dict[str, CitationSnapshot],
) -> WeatherSnapshot:
    if result is None:
        return WeatherSnapshot(
            kind=WeatherKind.UNAVAILABLE,
            unavailable_reason="provider_failure",
        )
    if result.kind is WeatherDataKind.UNAVAILABLE:
        citation_ids: tuple[str, ...] = ()
        if result.source is not None:
            citation = citation_from_source(result.source, scopes=("weather_unavailable",))
            citations[citation.citation_id] = citation
            citation_ids = (citation.citation_id,)
        return WeatherSnapshot(
            kind=WeatherKind.UNAVAILABLE,
            unavailable_reason=(
                result.unavailable_reason.value if result.unavailable_reason else "unknown"
            ),
            citation_ids=citation_ids,
        )
    if result.source is None:  # pragma: no cover - provider DTO invariant
        raise ValueError("available weather must have a source")
    citation = citation_from_source(result.source, scopes=("weather",))
    citations[citation.citation_id] = citation
    days = tuple(
        DailyWeatherSnapshot(
            local_date=day.local_date,
            condition=day.condition.value,
            temperature_min_celsius=day.temperature_min_celsius,
            temperature_max_celsius=day.temperature_max_celsius,
            precipitation_probability_percent=day.precipitation_probability_percent,
            precipitation_millimeters=day.precipitation_millimeters,
            wind_speed_kph=day.wind_speed_kph,
            summary=day.summary,
            citation_ids=(citation.citation_id,),
        )
        for day in result.days
    )
    return WeatherSnapshot(
        kind=WeatherKind(result.kind.value),
        days=days,
        citation_ids=(citation.citation_id,),
    )
