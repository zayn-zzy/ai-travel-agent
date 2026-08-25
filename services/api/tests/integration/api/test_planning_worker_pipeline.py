"""Real worker/orchestrator/publication combinations with deterministic boundaries."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from travel_planner.agents import worker_runtime
from travel_planner.agents.research import citation_from_source
from travel_planner.agents.runtime import FakeModelRunner
from travel_planner.agents.schemas import (
    AgentStage,
    CostCategorySnapshot,
    DraftCost,
    DraftDay,
    DraftItem,
    ItineraryDraft,
    ModelCritique,
    PlaceInterest,
    PricingBasisSnapshot,
    RequirementAnalysis,
)
from travel_planner.api.dependencies.auth import get_current_principal
from travel_planner.api.dependencies.database import get_database, get_database_session
from travel_planner.auth.security import CurrentPrincipal
from travel_planner.core.config import Settings
from travel_planner.jobs.runner import PlanningJobWorker
from travel_planner.main import create_app
from travel_planner.persistence import Base
from travel_planner.persistence.database import Database
from travel_planner.persistence.planning_models import AgentRun, PlanningJobEvent
from travel_planner.providers.contracts import (
    DailyWeather,
    GeocodeCandidate,
    GeocodeGranularity,
    GeocodeRequest,
    GeocodeResult,
    GeocodeStatus,
    GeoPoint,
    PlaceAutocompleteRequest,
    PlaceAutocompleteResult,
    PlaceCategory,
    PlaceDetailsRequest,
    PlaceDetailsResult,
    PlaceSearchRequest,
    PlaceSearchResult,
    PlaceSummary,
    ProviderError,
    ProviderErrorKind,
    ProviderReference,
    ProviderService,
    RouteElementStatus,
    RouteMatrixElement,
    RouteMatrixRequest,
    RouteMatrixResult,
    RoutingCapabilities,
    SourceMetadata,
    TravelMode,
    WeatherCondition,
    WeatherDataKind,
    WeatherRequest,
    WeatherResult,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
    from pathlib import Path

    from travel_planner.agents.orchestrator import PlanningProgressHook
    from travel_planner.agents.schemas import PlanningOutcome
    from travel_planner.agents.worker_runtime import PlanningWorkerRuntime
    from travel_planner.jobs.models import ClaimedPlanningJob
    from travel_planner.jobs.runner import PlanningRuntime
    from travel_planner.observability.runtime import ObservabilityState

NOW = datetime(2026, 8, 25, tzinfo=timezone.utc)
SOURCE = SourceMetadata(
    provider_id="fake_maps",
    retrieved_at=NOW,
    expires_at=NOW + timedelta(days=365),
)
PLACE_CITATION_ID = citation_from_source(SOURCE, scopes=("place",)).citation_id
PRIVATE_PROVIDER_LABEL = "PRIVATE_PROVIDER_LABEL_MUST_NOT_PERSIST"


@dataclass(frozen=True, slots=True)
class _PipelineHarness:
    client: TestClient
    database: Database
    settings: Settings
    observability: ObservabilityState


@pytest.fixture
def planning_pipeline_api(tmp_path: Path) -> Iterator[_PipelineHarness]:
    """Serve the API and worker against the same disposable database."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'planning-pipeline.sqlite3'}",
        poolclass=NullPool,
    )

    async def create_schema() -> None:
        async with engine.begin() as connection:
            await connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(create_schema())
    session_factory = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    database = Database(engine)
    settings = Settings(
        environment="test",
        openai_api_key=SecretStr("o" * 20),
        google_maps_api_key=SecretStr("g" * 20),
        open_meteo_api_key=SecretStr("w" * 20),
        agent_critic_repair_attempts=0,
    )
    app = create_app(settings)

    async def session_override() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            await session.execute(text("PRAGMA foreign_keys=ON"))
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def principal_override() -> CurrentPrincipal:
        return CurrentPrincipal(
            sub="cognito|planning-pipeline-owner",
            username=None,
            scopes=frozenset(),
        )

    app.dependency_overrides[get_database_session] = session_override
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_current_principal] = principal_override
    try:
        with TestClient(app) as client:
            yield _PipelineHarness(
                client=client,
                database=database,
                settings=settings,
                observability=cast("ObservabilityState", app.state.observability),
            )
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


class _MatchedGeocodingProvider:
    async def geocode(self, request: GeocodeRequest) -> GeocodeResult:
        return GeocodeResult(
            status=GeocodeStatus.MATCHED,
            candidates=(
                _geocode_candidate(
                    external_id="kyoto",
                    name="京都市",
                    location=GeoPoint(latitude=35.0116, longitude=135.7681),
                ),
            ),
            source=SOURCE,
        )


class _AmbiguousGeocodingProvider:
    async def geocode(self, request: GeocodeRequest) -> GeocodeResult:
        return GeocodeResult(
            status=GeocodeStatus.AMBIGUOUS,
            candidates=(
                _geocode_candidate(
                    external_id="private-alpha",
                    name=PRIVATE_PROVIDER_LABEL,
                    location=GeoPoint(latitude=35.0116, longitude=135.7681),
                ),
                _geocode_candidate(
                    external_id="private-beta",
                    name="PRIVATE_SECOND_CANDIDATE",
                    location=GeoPoint(latitude=34.6937, longitude=135.5023),
                ),
            ),
            source=SOURCE,
        )


class _PlacesProvider:
    async def search_places(self, request: PlaceSearchRequest) -> PlaceSearchResult:
        return PlaceSearchResult(
            items=(
                PlaceSummary(
                    reference=ProviderReference(
                        provider_id="fake_maps",
                        external_id="museum",
                    ),
                    name_display="京都国立博物馆",
                    name_local="京都国立博物館",
                    formatted_address="京都市东山区",
                    location=GeoPoint(latitude=34.9900, longitude=135.7720),
                    categories=(PlaceCategory.CULTURE,),
                    source=SOURCE,
                ),
            ),
            source=SOURCE,
        )

    async def autocomplete_places(
        self,
        request: PlaceAutocompleteRequest,
    ) -> PlaceAutocompleteResult:
        raise AssertionError("autocomplete must not run during planning")

    async def get_place_details(self, request: PlaceDetailsRequest) -> PlaceDetailsResult:
        raise AssertionError("place details must not run during bounded planning")


class _WeatherProvider:
    async def get_weather(self, request: WeatherRequest) -> WeatherResult:
        return WeatherResult(
            kind=WeatherDataKind.FORECAST,
            days=(
                DailyWeather(
                    local_date=request.start_date,
                    condition=WeatherCondition.CLEAR,
                    temperature_min_celsius=16.0,
                    temperature_max_celsius=24.0,
                    precipitation_probability_percent=10.0,
                ),
            ),
            source=SOURCE,
        )


class _DegradedWeatherProvider:
    calls = 0

    async def get_weather(self, request: WeatherRequest) -> WeatherResult:
        self.calls += 1
        raise ProviderError(
            service=ProviderService.WEATHER,
            operation="get_weather",
            kind=ProviderErrorKind.TIMEOUT,
        )


class _RoutingProvider:
    async def get_capabilities(self) -> RoutingCapabilities:
        return RoutingCapabilities(
            supported_modes=(TravelMode.TRANSIT,),
            max_origins=10,
            max_destinations=10,
            max_elements=100,
            supports_departure_time=True,
        )

    async def compute_route_matrix(
        self,
        request: RouteMatrixRequest,
    ) -> RouteMatrixResult:
        origin_ids = tuple(item.waypoint_id for item in request.origins)
        destination_ids = tuple(item.waypoint_id for item in request.destinations)
        return RouteMatrixResult(
            mode=request.mode,
            origin_ids=origin_ids,
            destination_ids=destination_ids,
            elements=tuple(
                RouteMatrixElement(
                    origin_id=origin,
                    destination_id=destination,
                    status=RouteElementStatus.ROUTE_FOUND,
                    distance_meters=0 if origin == destination else 1_000,
                    duration_seconds=0 if origin == destination else 600,
                )
                for origin in origin_ids
                for destination in destination_ids
            ),
            source=SOURCE,
        )


def test_real_worker_orchestrator_publishes_api_detail(
    planning_pipeline_api: _PipelineHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A claimed job traverses the real orchestrator and immutable publisher."""
    started = _start_plan(planning_pipeline_api, key="pipeline-success")
    model = _publishing_model()
    _install_external_fakes(monkeypatch, model=model)

    assert _run_worker(planning_pipeline_api) is True

    job = planning_pipeline_api.client.get(f"/api/v1/jobs/{started['job_id']}")
    assert job.status_code == HTTPStatus.OK
    assert job.json()["status"] == "succeeded"
    assert job.json()["stage"] == "complete"
    assert job.json()["progress"] == 100
    plan = planning_pipeline_api.client.get(f"/api/v1/plans/{started['plan_id']}")
    assert plan.json()["current_version_no"] == 1
    assert plan.json()["status"] == "ready"

    detail = planning_pipeline_api.client.get(f"/api/v1/plans/{started['plan_id']}/versions/1")
    assert detail.status_code == HTTPStatus.OK
    body = detail.json()
    assert body["summary"] == "可验证的京都文化行程"
    assert body["timezone"] == "Asia/Tokyo"
    assert body["budget_status"] == "within"
    assert body["days"][0]["weather"]["kind"] == "forecast"
    assert body["days"][0]["items"][0]["provider_place_id"] == "fake_maps:museum"
    assert body["days"][0]["items"][0]["coordinates"] == {
        "latitude": 34.99,
        "longitude": 135.772,
    }
    assert body["cost_items"]
    assert body["sources"]


def test_provider_degradation_still_publishes_explicit_unavailability(
    planning_pipeline_api: _PipelineHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An optional weather timeout is durable degradation, not fabricated data."""
    started = _start_plan(planning_pipeline_api, key="pipeline-degraded")
    weather = _DegradedWeatherProvider()
    _install_external_fakes(
        monkeypatch,
        model=_publishing_model(),
        weather=weather,
    )

    assert _run_worker(planning_pipeline_api) is True

    job = planning_pipeline_api.client.get(f"/api/v1/jobs/{started['job_id']}").json()
    detail = planning_pipeline_api.client.get(
        f"/api/v1/plans/{started['plan_id']}/versions/1"
    ).json()
    assert job["status"] == "succeeded"
    assert weather.calls == planning_pipeline_api.settings.agent_provider_max_attempts
    assert detail["validation_status"] == "degraded"
    assert "weather_unavailable" in detail["warnings"]
    assert detail["days"][0]["weather"] == {
        "kind": "unavailable",
        "condition": None,
        "temperature_min_celsius": None,
        "temperature_max_celsius": None,
        "precipitation_probability_percent": None,
        "precipitation_millimeters": None,
        "wind_speed_kph": None,
        "unavailable_reason": "provider_failure",
        "source_key": None,
    }
    assert all(
        fact["entity_type"] != "weather" for source in detail["sources"] for fact in source["facts"]
    )


def test_invalid_model_output_fails_without_installing_a_current_version(
    planning_pipeline_api: _PipelineHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A schema-invalid composer result fails closed before publication."""
    started = _start_plan(planning_pipeline_api, key="pipeline-invalid")
    model = FakeModelRunner(
        {
            AgentStage.REQUIREMENT_ANALYST: (_analysis(),),
            AgentStage.COMPOSER: (ValueError("raw invalid model output must stay local"),),
        }
    )
    _install_external_fakes(monkeypatch, model=model)

    assert _run_worker(planning_pipeline_api) is True

    job = planning_pipeline_api.client.get(f"/api/v1/jobs/{started['job_id']}").json()
    plan = planning_pipeline_api.client.get(f"/api/v1/plans/{started['plan_id']}").json()
    versions = planning_pipeline_api.client.get(
        f"/api/v1/plans/{started['plan_id']}/versions"
    ).json()
    assert job["status"] == "failed"
    assert job["error_code"] == "invalid_model_output"
    assert job["latest_event"]["payload"]["code"] == "invalid_model_output"
    assert plan["status"] == "failed"
    assert plan["current_version_no"] is None
    assert versions["items"] == []
    assert "raw invalid model output" not in json.dumps(job)
    missing = planning_pipeline_api.client.get(f"/api/v1/plans/{started['plan_id']}/versions/1")
    assert missing.status_code == HTTPStatus.NOT_FOUND
    assert missing.json()["code"] == "plan_version_not_found"


def test_needs_input_persists_only_a_stable_question_code(
    planning_pipeline_api: _PipelineHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider-derived question text never crosses the durable worker boundary."""
    started = _start_plan(planning_pipeline_api, key="pipeline-needs-input")
    model = FakeModelRunner({AgentStage.REQUIREMENT_ANALYST: (_analysis(),)})
    _install_external_fakes(
        monkeypatch,
        model=model,
        geocoding=_AmbiguousGeocodingProvider(),
    )

    outcomes: list[PlanningOutcome] = []
    assert _run_worker(planning_pipeline_api, captured_outcomes=outcomes) is True
    raw_question = outcomes[0].questions[0]
    assert PRIVATE_PROVIDER_LABEL in raw_question
    assert "PRIVATE_SECOND_CANDIDATE" in raw_question

    response = planning_pipeline_api.client.get(f"/api/v1/jobs/{started['job_id']}")
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["status"] == "needs_input"
    assert body["question_codes"] == ["confirm_destination"]
    assert body["latest_event"]["payload"]["question_codes"] == ["confirm_destination"]
    assert body["latest_event"]["payload"]["code"] == "planning_needs_input"
    assert "questions" not in body
    assert PRIVATE_PROVIDER_LABEL not in response.text

    durable = asyncio.run(
        _durable_worker_state(
            planning_pipeline_api.database,
            job_id=UUID(str(started["job_id"])),
        )
    )
    durable_json = json.dumps(durable, ensure_ascii=False, sort_keys=True)
    assert PRIVATE_PROVIDER_LABEL not in durable_json
    assert "PRIVATE_SECOND_CANDIDATE" not in durable_json
    assert [
        payload["question_codes"]
        for payload in durable["event_payloads"]
        if payload.get("question_codes")
    ] == [["confirm_destination"]]
    events = planning_pipeline_api.client.get(f"/api/v1/jobs/{started['job_id']}/events")
    assert events.status_code == HTTPStatus.OK
    assert "confirm_destination" in events.text
    assert PRIVATE_PROVIDER_LABEL not in events.text
    plan = planning_pipeline_api.client.get(f"/api/v1/plans/{started['plan_id']}").json()
    assert plan["current_version_no"] is None


def _start_plan(harness: _PipelineHarness, *, key: str) -> dict[str, Any]:
    trip = harness.client.post(
        "/api/v1/trips",
        json={
            "destination": "Kyoto, Japan",
            "start_date": "2026-10-10",
            "end_date": "2026-10-10",
            "budget": {"amount_minor": 100_000, "currency": "JPY"},
            "party": [{"age_group": "adult", "mobility_profile": "standard", "count": 2}],
            "preferences": [],
            "pace": "moderate",
            "timezone": "Asia/Tokyo",
        },
    )
    assert trip.status_code == HTTPStatus.CREATED
    started = harness.client.post(
        f"/api/v1/trips/{trip.json()['id']}/plans",
        headers={"Idempotency-Key": key},
    )
    assert started.status_code == HTTPStatus.ACCEPTED
    return cast("dict[str, Any]", started.json())


def _run_worker(
    harness: _PipelineHarness,
    *,
    captured_outcomes: list[PlanningOutcome] | None = None,
) -> bool:
    runtime = worker_runtime.create_runtime(
        settings=harness.settings,
        database=harness.database,
    )
    worker_runtime_value = cast("PlanningRuntime", runtime)
    if captured_outcomes is not None:
        worker_runtime_value = _CapturingRuntime(runtime, captured_outcomes)
    worker = PlanningJobWorker(
        database=harness.database,
        settings=harness.settings,
        observability=harness.observability,
        runtime=worker_runtime_value,
        worker_id="pipeline-worker",
    )
    return asyncio.run(worker.run_once())


class _CapturingRuntime:
    """Observe the process-local outcome without changing worker settlement."""

    def __init__(
        self,
        delegate: PlanningWorkerRuntime,
        outcomes: list[PlanningOutcome],
    ) -> None:
        self._delegate = delegate
        self._outcomes = outcomes

    async def execute(
        self,
        job: ClaimedPlanningJob,
        *,
        progress_hook: Callable[[object], Awaitable[None]],
    ) -> PlanningOutcome:
        outcome = await self._delegate.execute(
            job,
            progress_hook=cast("PlanningProgressHook", progress_hook),
        )
        self._outcomes.append(outcome)
        return outcome


def _install_external_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    model: FakeModelRunner,
    geocoding: object | None = None,
    weather: object | None = None,
) -> None:
    monkeypatch.setattr(
        worker_runtime,
        "OpenAIAgentsSDKRunner",
        lambda *args, **kwargs: model,
    )
    providers = {
        "create_geocoding_provider": geocoding or _MatchedGeocodingProvider(),
        "create_places_provider": _PlacesProvider(),
        "create_weather_provider": weather or _WeatherProvider(),
        "create_routing_provider": _RoutingProvider(),
    }
    for factory_name, provider in providers.items():
        monkeypatch.setattr(worker_runtime, factory_name, _provider_factory(provider))


def _provider_factory(provider: object) -> Callable[[Settings], Any]:
    @asynccontextmanager
    async def factory(settings: Settings) -> AsyncIterator[object]:
        yield provider

    return factory


def _publishing_model() -> FakeModelRunner:
    return FakeModelRunner(
        {
            AgentStage.REQUIREMENT_ANALYST: (_analysis(),),
            AgentStage.COMPOSER: (_draft(),),
            AgentStage.CRITIC: (ModelCritique(publishable=True),),
        }
    )


def _analysis() -> RequirementAnalysis:
    return RequirementAnalysis(
        interests=(PlaceInterest.CULTURE,),
        search_terms=("博物馆",),
    )


def _draft() -> ItineraryDraft:
    costs = (
        DraftCost(
            cost_id="food",
            category=CostCategorySnapshot.FOOD,
            pricing_basis=PricingBasisSnapshot.PER_PERSON,
            lower_minor=2_000,
            upper_minor=3_000,
            currency="JPY",
            assumption="应用估算的每人每日餐饮范围",
        ),
        DraftCost(
            cost_id="local_transport",
            category=CostCategorySnapshot.LOCAL_TRANSPORT,
            pricing_basis=PricingBasisSnapshot.FIXED,
            lower_minor=1_000,
            upper_minor=2_000,
            currency="JPY",
            assumption="应用估算的当地交通范围",
        ),
        DraftCost(
            cost_id="accommodation",
            category=CostCategorySnapshot.ACCOMMODATION,
            pricing_basis=PricingBasisSnapshot.PER_NIGHT,
            lower_minor=8_000,
            upper_minor=12_000,
            currency="JPY",
            assumption="应用估算的每晚住宿范围",
        ),
    )
    return ItineraryDraft(
        days=(
            DraftDay(
                local_date=date(2026, 10, 10),
                items=(
                    DraftItem(
                        item_id="museum_1",
                        place_id="fake_maps:museum",
                        duration_minutes=60,
                        rationale="符合文化兴趣",
                        citation_ids=(PLACE_CITATION_ID,),
                        costs=costs,
                    ),
                ),
            ),
        ),
        summary="可验证的京都文化行程",
    )


def _geocode_candidate(
    *,
    external_id: str,
    name: str,
    location: GeoPoint,
) -> GeocodeCandidate:
    return GeocodeCandidate(
        reference=ProviderReference(provider_id="fake_maps", external_id=external_id),
        name_display=name,
        formatted_address=f"日本{name}",
        location=location,
        timezone="Asia/Tokyo",
        granularity=GeocodeGranularity.CITY,
        country_code="JP",
        source=SOURCE,
    )


async def _durable_worker_state(
    database: Database,
    *,
    job_id: UUID,
) -> dict[str, list[dict[str, Any]]]:
    async with database.transaction() as session:
        event_payloads = list(
            await session.scalars(
                select(PlanningJobEvent.payload)
                .where(PlanningJobEvent.job_id == job_id)
                .order_by(PlanningJobEvent.sequence)
            )
        )
        run_rows = list(
            await session.execute(
                select(AgentRun.audit, AgentRun.token_usage).where(AgentRun.job_id == job_id)
            )
        )
    return {
        "event_payloads": event_payloads,
        "run_audits": [row.audit for row in run_rows],
        "run_token_usage": [row.token_usage for row in run_rows],
    }
