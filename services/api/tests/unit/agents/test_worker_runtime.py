"""Integration-style tests for the Agent worker composition boundary."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import pytest

from travel_planner.agents import worker_runtime
from travel_planner.agents.worker_runtime import (
    PlanningRuntimeConfigurationError,
    create_runtime,
)
from travel_planner.core.config import Settings
from travel_planner.jobs.errors import TerminalJobError
from travel_planner.jobs.models import ClaimedPlanningJob, PlanningQueueMessage
from travel_planner.observability.context import CorrelationCarrier
from travel_planner.persistence.models import (
    ParticipantAgeGroup,
    Trip,
    TripPace,
    TripParticipant,
    TripPreference,
    TripStatus,
    User,
)
from travel_planner.persistence.planning_models import (
    Plan,
    PlanningJobType,
    PlanStatus,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from travel_planner.agents.orchestrator import PlanningProgressHook, PlanningProviders
    from travel_planner.agents.schemas import PlanningOutcome, TripSnapshot
    from travel_planner.persistence.database import Database

OWNER_ID = UUID("0c3fe82a-64bb-4bf4-8c65-f84995115b18")
TRIP_ID = UUID("d2fb70fc-4568-4554-8cca-c9ff93638d8e")
PLAN_ID = UUID("891e67dd-3bd7-4590-905a-ab50a58403bc")
JOB_ID = UUID("c6876318-5f13-4ee4-9a5d-702f45fc9e89")


class FakeSession:
    def __init__(self, database: FakeDatabase, plan: Plan | None) -> None:
        self._database = database
        self._plan = plan

    async def scalar(self, _statement: object) -> Plan | None:
        assert self._database.active
        return self._plan


class FakeDatabase:
    def __init__(self, plan: Plan | None) -> None:
        self.plan = plan
        self.active = False
        self.transactions = 0

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[FakeSession]:
        assert not self.active
        self.active = True
        self.transactions += 1
        try:
            yield FakeSession(self, self.plan)
        finally:
            self.active = False


def _settings(**changes: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "openai_api_key": "o" * 20,
        "google_maps_api_key": "g" * 20,
        "open_meteo_api_key": "w" * 20,
    }
    values.update(changes)
    return Settings(**values)  # type: ignore[arg-type]


def _plan() -> Plan:
    owner = User(
        id=OWNER_ID,
        identity_subject="worker-runtime-test",
        locale="zh-CN",
        home_currency="JPY",
    )
    participant = TripParticipant(
        id=UUID("f833ecdc-f60d-4dd8-a610-3741bf66bc4d"),
        trip_id=TRIP_ID,
        age_group=ParticipantAgeGroup.ADULT,
        mobility_profile="standard",
        count=2,
    )
    preference = TripPreference(
        id=UUID("57497cac-3a04-42ff-8524-afcd7b20b154"),
        trip_id=TRIP_ID,
        category="culture",
        value="museums",
        weight=Decimal("0.75"),
        hard_constraint=False,
    )
    trip = Trip(
        id=TRIP_ID,
        owner_id=OWNER_ID,
        owner=owner,
        title="京都之旅",
        destination_text="Kyoto, Japan",
        destination_place_id=None,
        start_date=date(2026, 9, 1),
        end_date=date(2026, 9, 2),
        budget_minor=100_000,
        currency="JPY",
        party_size=2,
        status=TripStatus.READY,
        pace=TripPace.MODERATE,
        timezone="Asia/Tokyo",
        special_requirements=None,
        revision=3,
        participants=[participant],
        preferences=[preference],
    )
    return Plan(
        id=PLAN_ID,
        trip_id=TRIP_ID,
        trip_revision=3,
        status=PlanStatus.GENERATING,
        trip=trip,
    )


def _claimed_job() -> ClaimedPlanningJob:
    correlation = CorrelationCarrier(
        request_id="worker-runtime-test",
        traceparent="00-11111111111111111111111111111111-2222222222222222-01",
    )
    return ClaimedPlanningJob(
        id=JOB_ID,
        plan_id=PLAN_ID,
        requested_by=OWNER_ID,
        type=PlanningJobType.INITIAL_PLAN,
        attempt_count=1,
        max_attempts=2,
        worker_id="worker-test",
        message=PlanningQueueMessage(job_id=JOB_ID, correlation=correlation),
    )


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    database: FakeDatabase,
    events: list[str],
    *,
    outcome: object,
    error: Exception | None = None,
) -> dict[str, object]:
    captured: dict[str, object] = {}

    def provider_factory(label: str) -> Callable[..., Any]:
        @asynccontextmanager
        async def factory(_settings_value: Settings) -> AsyncIterator[object]:
            assert not database.active
            events.append(f"open:{label}")
            try:
                yield object()
            finally:
                events.append(f"close:{label}")

        return factory

    monkeypatch.setattr(
        worker_runtime,
        "create_geocoding_provider",
        provider_factory("geocoding"),
    )
    monkeypatch.setattr(
        worker_runtime,
        "create_places_provider",
        provider_factory("places"),
    )
    monkeypatch.setattr(
        worker_runtime,
        "create_weather_provider",
        provider_factory("weather"),
    )
    monkeypatch.setattr(
        worker_runtime,
        "create_routing_provider",
        provider_factory("routing"),
    )

    class FakeRunner:
        def __init__(self, *args: object, **kwargs: object) -> None:
            assert not database.active
            captured["runner_args"] = args
            captured["runner_kwargs"] = kwargs

    class FakeOrchestrator:
        def __init__(self, *args: object, **kwargs: object) -> None:
            assert not database.active
            captured["orchestrator_args"] = args
            captured["orchestrator_kwargs"] = kwargs

        async def plan(
            self,
            trip: TripSnapshot,
            providers: PlanningProviders,
            *,
            progress_hook: PlanningProgressHook,
        ) -> PlanningOutcome:
            assert not database.active
            captured["trip"] = trip
            captured["providers"] = providers
            captured["progress_hook"] = progress_hook
            events.append("plan")
            if error is not None:
                raise error
            return cast("PlanningOutcome", outcome)

    monkeypatch.setattr(worker_runtime, "OpenAIAgentsSDKRunner", FakeRunner)
    monkeypatch.setattr(worker_runtime, "PlanningOrchestrator", FakeOrchestrator)
    return captured


def test_execute_detaches_snapshot_before_external_calls_and_passes_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase(_plan())
    events: list[str] = []
    expected_outcome = object()
    captured = _install_fakes(
        monkeypatch,
        database,
        events,
        outcome=expected_outcome,
    )
    runtime = create_runtime(
        settings=_settings(),
        database=cast("Database", database),
    )

    async def progress_hook(_event: object) -> None:
        return None

    actual = asyncio.run(
        runtime.execute(
            _claimed_job(),
            progress_hook=cast("PlanningProgressHook", progress_hook),
        )
    )

    assert actual is expected_outcome
    assert database.transactions == 1
    assert database.active is False
    assert captured["progress_hook"] is progress_hook
    snapshot = cast("TripSnapshot", captured["trip"])
    assert snapshot.trip_id == TRIP_ID
    assert snapshot.revision == 3
    assert snapshot.party_size == 2
    assert snapshot.preferences[0].weight == 0.75
    assert snapshot.region_code is None
    assert events == [
        "open:geocoding",
        "open:places",
        "open:weather",
        "open:routing",
        "plan",
        "close:routing",
        "close:weather",
        "close:places",
        "close:geocoding",
    ]


def test_execute_closes_every_provider_when_orchestration_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = FakeDatabase(_plan())
    events: list[str] = []
    _install_fakes(
        monkeypatch,
        database,
        events,
        outcome=object(),
        error=RuntimeError("safe fake failure"),
    )
    runtime = create_runtime(
        settings=_settings(),
        database=cast("Database", database),
    )

    async def progress_hook(_event: object) -> None:
        return None

    with pytest.raises(RuntimeError, match="safe fake failure"):
        asyncio.run(
            runtime.execute(
                _claimed_job(),
                progress_hook=cast("PlanningProgressHook", progress_hook),
            )
        )
    assert database.active is False
    assert events[-4:] == [
        "close:routing",
        "close:weather",
        "close:places",
        "close:geocoding",
    ]


def test_factory_fails_fast_with_safe_classifiable_missing_configuration() -> None:
    database = FakeDatabase(_plan())
    with pytest.raises(PlanningRuntimeConfigurationError) as caught:
        create_runtime(
            settings=_settings(
                openai_api_key=None,
                google_maps_api_key=None,
                open_meteo_api_key=None,
            ),
            database=cast("Database", database),
        )
    assert str(caught.value) == "planning_runtime_not_configured"
    assert caught.value.missing_components == (
        "model",
        "geocoding",
        "places",
        "routing",
        "weather",
    )


def test_invalid_or_stale_trip_is_terminal_and_never_opens_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan()
    plan.trip_revision = 2
    database = FakeDatabase(plan)

    def forbidden_factory(_settings_value: Settings) -> object:
        pytest.fail("provider resource opened for invalid planning input")

    monkeypatch.setattr(worker_runtime, "create_geocoding_provider", forbidden_factory)
    runtime = create_runtime(
        settings=_settings(),
        database=cast("Database", database),
    )

    async def progress_hook(_event: object) -> None:
        return None

    with pytest.raises(TerminalJobError) as caught:
        asyncio.run(
            runtime.execute(
                _claimed_job(),
                progress_hook=cast("PlanningProgressHook", progress_hook),
            )
        )
    assert caught.value.code == "planning_input_invalid"
    assert database.active is False
