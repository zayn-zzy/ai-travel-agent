"""Worker composition root for the detached planning-agent workflow.

The durable job runner owns database state transitions.  This adapter performs
one short, eager database read, converts it to an immutable ``TripSnapshot``,
and only then opens model/provider resources.  Consequently no SQLAlchemy
session can be retained across an external call.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import TYPE_CHECKING, cast

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from travel_planner.agents.orchestrator import (
    PlanningOrchestrator,
    PlanningProgressHook,
    PlanningProviders,
)
from travel_planner.agents.runtime import AgentRuntimeConfig, OpenAIAgentsSDKRunner
from travel_planner.agents.schemas import (
    MoneySnapshot,
    ParticipantAgeGroup,
    ParticipantSnapshot,
    PlanningOutcome,
    PreferenceSnapshot,
    TripPace,
    TripSnapshot,
)
from travel_planner.jobs.errors import TerminalJobError
from travel_planner.persistence.models import Trip, TripStatus
from travel_planner.persistence.planning_models import Plan
from travel_planner.providers.geocoding import (
    GeocodingConfigurationError,
    create_geocoding_provider,
)
from travel_planner.providers.places import (
    PlacesConfigurationError,
    create_places_provider,
)
from travel_planner.providers.routing import (
    RoutingConfigurationError,
    create_routing_provider,
)
from travel_planner.providers.weather import (
    WeatherConfigurationError,
    create_weather_provider,
)

if TYPE_CHECKING:
    from travel_planner.core.config import Settings
    from travel_planner.jobs.models import ClaimedPlanningJob
    from travel_planner.persistence.database import Database

_CONFIGURATION_ERROR_TYPES = (
    GeocodingConfigurationError,
    PlacesConfigurationError,
    WeatherConfigurationError,
    RoutingConfigurationError,
)


class PlanningRuntimeConfigurationError(RuntimeError):
    """A safe, classifiable worker-startup configuration failure."""

    code = "planning_runtime_not_configured"

    def __init__(self, missing_components: tuple[str, ...]) -> None:
        super().__init__(self.code)
        self.missing_components = missing_components


class PlanningWorkerRuntime:
    """Load a detached Trip and own provider resources for each execution."""

    def __init__(
        self,
        *,
        settings: Settings,
        database: Database,
        config: AgentRuntimeConfig,
    ) -> None:
        self._settings = settings
        self._database = database
        self._config = config

    async def execute(
        self,
        claimed_job: ClaimedPlanningJob,
        *,
        progress_hook: PlanningProgressHook,
    ) -> PlanningOutcome:
        """Plan outside the short snapshot-loading database transaction."""
        trip = await self._load_trip_snapshot(claimed_job)
        try:
            async with AsyncExitStack() as resources:
                geocoding = await resources.enter_async_context(
                    create_geocoding_provider(self._settings)
                )
                places = await resources.enter_async_context(create_places_provider(self._settings))
                weather = await resources.enter_async_context(
                    create_weather_provider(self._settings)
                )
                routing = await resources.enter_async_context(
                    create_routing_provider(self._settings)
                )
                model_runner = OpenAIAgentsSDKRunner(
                    self._config,
                    api_key=self._settings.openai_api_key,
                )
                orchestrator = PlanningOrchestrator(self._config, model_runner)
                return await orchestrator.plan(
                    trip,
                    PlanningProviders(
                        geocoding=geocoding,
                        places=places,
                        weather=weather,
                        routing=routing,
                    ),
                    progress_hook=progress_hook,
                )
        except _CONFIGURATION_ERROR_TYPES:
            # Provider constructors use safe messages today, but normalize the
            # boundary so future adapter details never enter worker/event logs.
            raise PlanningRuntimeConfigurationError(("provider",)) from None

    async def _load_trip_snapshot(self, claimed_job: ClaimedPlanningJob) -> TripSnapshot:
        async with self._database.transaction() as session:
            statement = (
                select(Plan)
                .options(
                    joinedload(Plan.trip).joinedload(Trip.owner),
                    joinedload(Plan.trip).selectinload(Trip.participants),
                    joinedload(Plan.trip).selectinload(Trip.preferences),
                )
                .where(
                    Plan.id == claimed_job.plan_id,
                    Plan.trip.has(Trip.owner_id == claimed_job.requested_by),
                )
            )
            plan = cast("Plan | None", await session.scalar(statement))
            if plan is None:
                raise TerminalJobError("planning_input_invalid")
            trip = cast("Trip", plan.trip)
            if (
                trip.owner_id != claimed_job.requested_by
                or trip.status is not TripStatus.READY
                or trip.revision != plan.trip_revision
                or trip.id != plan.trip_id
                or trip.party_size != sum(group.count for group in trip.participants)
            ):
                raise TerminalJobError("planning_input_invalid")
            try:
                return _snapshot_from_trip(trip)
            except (AttributeError, TypeError, ValueError, ValidationError):
                raise TerminalJobError("planning_input_invalid") from None

    async def aclose(self) -> None:
        """Compatibility hook; resources are scoped to each ``execute`` call."""


def create_runtime(*, settings: Settings, database: Database) -> PlanningWorkerRuntime:
    """Build the worker runtime entirely from the injected validated Settings."""
    missing_components: list[str] = []
    if settings.openai_api_key is None:
        missing_components.append("model")
    if settings.google_maps_api_key is None:
        missing_components.extend(("geocoding", "places", "routing"))
    if settings.open_meteo_api_key is None:
        missing_components.append("weather")
    if missing_components:
        raise PlanningRuntimeConfigurationError(tuple(missing_components))
    return PlanningWorkerRuntime(
        settings=settings,
        database=database,
        config=_agent_config_from_settings(settings),
    )


def _agent_config_from_settings(settings: Settings) -> AgentRuntimeConfig:
    return AgentRuntimeConfig(
        agent_model=settings.agent_model,
        agent_max_turns=settings.agent_max_turns,
        agent_max_total_tokens=settings.agent_max_total_tokens,
        agent_max_output_tokens_per_call=settings.agent_max_output_tokens_per_call,
        agent_max_cost_microusd=settings.agent_max_cost_microusd,
        agent_input_cost_microusd_per_million_tokens=(
            settings.agent_input_cost_microusd_per_million_tokens
        ),
        agent_output_cost_microusd_per_million_tokens=(
            settings.agent_output_cost_microusd_per_million_tokens
        ),
        agent_max_tool_calls=settings.agent_max_tool_calls,
        agent_tool_timeout_seconds=settings.agent_tool_timeout_seconds,
        agent_wall_clock_timeout_seconds=settings.agent_wall_clock_timeout_seconds,
        agent_provider_max_attempts=settings.agent_provider_max_attempts,
        agent_critic_repair_attempts=settings.agent_critic_repair_attempts,
        agent_sdk_tracing_enabled=settings.agent_sdk_tracing_enabled,
    )


def _snapshot_from_trip(trip: Trip) -> TripSnapshot:
    participants = tuple(
        ParticipantSnapshot(
            age_group=ParticipantAgeGroup(_enum_value(group.age_group)),
            mobility_profile=group.mobility_profile,
            count=group.count,
        )
        for group in sorted(
            trip.participants,
            key=lambda value: (
                _enum_value(value.age_group),
                value.mobility_profile.casefold(),
                str(value.id),
            ),
        )
    )
    preferences = tuple(
        PreferenceSnapshot(
            category=preference.category,
            value=preference.value,
            weight=float(preference.weight),
            hard_constraint=preference.hard_constraint,
        )
        for preference in sorted(
            trip.preferences,
            key=lambda value: (
                value.category.casefold(),
                value.value.casefold(),
                str(value.id),
            ),
        )
    )
    return TripSnapshot(
        trip_id=trip.id,
        revision=trip.revision,
        destination=trip.destination_text,
        destination_place_id=trip.destination_place_id,
        start_date=trip.start_date,
        end_date=trip.end_date,
        timezone=trip.timezone,
        locale=trip.owner.locale,
        # Region is not currently authoritative Trip data.  Omitting a guessed
        # country avoids silently biasing geocoding away from the user's text.
        region_code=None,
        budget=MoneySnapshot(
            amount_minor=trip.budget_minor,
            currency=trip.currency,
        ),
        party=participants,
        preferences=preferences,
        pace=TripPace(_enum_value(trip.pace)),
        special_requirements=trip.special_requirements,
    )


def _enum_value(value: object) -> str:
    raw = getattr(value, "value", value)
    if not isinstance(raw, str):
        raise TypeError("persistence enum has an invalid shape")
    return raw


__all__ = [
    "PlanningRuntimeConfigurationError",
    "PlanningWorkerRuntime",
    "create_runtime",
]
