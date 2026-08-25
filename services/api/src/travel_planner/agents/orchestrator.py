"""Framework-free orchestration for one complete initial planning run."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Protocol

from pydantic import ValidationError

from travel_planner.agents.composer import Composer, ComposerValidationError
from travel_planner.agents.critic import PublicationGate
from travel_planner.agents.optimization import (
    OptimizationFailureCode,
    OptimizationPipeline,
    PlanOptimizationError,
)
from travel_planner.agents.requirements import RequirementAnalyst
from travel_planner.agents.research import (
    ResearchFailure,
    ResearchFailureCode,
    ResearchNeedsInput,
    ResearchProviders,
    ResearchWorkflow,
)
from travel_planner.agents.runtime import (
    AgentBudgetExceeded,
    AgentRuntimeConfig,
    ExecutionBudget,
    ModelRunner,
    SensitiveTextPolicy,
    canonical_input_hash,
)
from travel_planner.agents.schemas import (
    CriticIssue,
    CriticSeverity,
    GateDecision,
    PlanningFailureCode,
    PlanningOutcome,
    PlanningProgressEvent,
    PlanningProgressStage,
    PlanningProgressState,
    PlanningStatus,
    PublishedPlanSnapshot,
    TripSnapshot,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from travel_planner.providers.contracts import (
        GeocodingProvider,
        PlacesProvider,
        RoutingProvider,
        WeatherProvider,
    )


@dataclass(frozen=True, slots=True)
class PlanningProviders:
    """The four provider resources whose lifecycle is owned by the worker."""

    geocoding: GeocodingProvider
    places: PlacesProvider
    weather: WeatherProvider
    routing: RoutingProvider


class PlanningProgressHook(Protocol):
    """Async stage callback used by workers for events, cancellation, and leases."""

    async def __call__(self, event: PlanningProgressEvent) -> None:
        """Handle one non-sensitive, bounded progress transition."""
        ...


class PlanningCancelled(asyncio.CancelledError):
    """Cancellation sentinel that propagates immediately out of the orchestrator."""


class ProgressHookError(Exception):
    """A non-cancellation callback failure that must not look like a model failure."""


class PlanningOrchestrator:
    """Compose Agent stages without holding an HTTP request or database session."""

    def __init__(
        self,
        config: AgentRuntimeConfig,
        model_runner: ModelRunner,
        *,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sensitive_text_policy: SensitiveTextPolicy | None = None,
    ) -> None:
        self._config = config
        self._model_runner = model_runner
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._monotonic = monotonic
        self._sensitive_text_policy = sensitive_text_policy

    async def plan(
        self,
        trip: TripSnapshot,
        providers: PlanningProviders,
        *,
        evaluated_at: datetime | None = None,
        progress_hook: PlanningProgressHook | None = None,
    ) -> PlanningOutcome:
        """Return a JSON-ready terminal outcome; never mutate persistence state."""
        input_hash = canonical_input_hash(trip)
        budget = ExecutionBudget(
            self._config,
            input_hash=input_hash,
            monotonic=self._monotonic,
        )
        evaluated = evaluated_at or self._clock()
        if evaluated.tzinfo is None or evaluated.utcoffset() != timezone.utc.utcoffset(None):
            raise ValueError("evaluated_at must be UTC-aware")
        analyst = RequirementAnalyst(
            self._model_runner,
            budget,
            sensitive_text_policy=self._sensitive_text_policy,
        )
        research = ResearchWorkflow(
            ResearchProviders(
                geocoding=providers.geocoding,
                places=providers.places,
                weather=providers.weather,
            ),
            budget,
        )
        composer = Composer(self._model_runner, budget)
        optimizer = OptimizationPipeline(providers.routing, budget)
        gate = PublicationGate(self._model_runner, budget)

        try:
            await _emit(
                progress_hook,
                PlanningProgressStage.REQUIREMENTS,
                PlanningProgressState.STARTED,
                0,
            )
            brief = await analyst.analyze(trip)
            await _emit(
                progress_hook,
                PlanningProgressStage.REQUIREMENTS,
                PlanningProgressState.COMPLETED,
                10,
            )
            if brief.blocking_questions:
                return PlanningOutcome(
                    status=PlanningStatus.NEEDS_INPUT,
                    questions=brief.blocking_questions,
                    audit=budget.audit(),
                )
            await _emit(
                progress_hook,
                PlanningProgressStage.RESEARCH,
                PlanningProgressState.STARTED,
                10,
            )
            candidates = await research.research(brief)
            await _emit(
                progress_hook,
                PlanningProgressStage.RESEARCH,
                PlanningProgressState.COMPLETED,
                35,
            )
            await _emit(
                progress_hook,
                PlanningProgressStage.COMPOSE,
                PlanningProgressState.STARTED,
                35,
            )
            draft = await composer.compose(brief, candidates)
            await _emit(
                progress_hook,
                PlanningProgressStage.COMPOSE,
                PlanningProgressState.COMPLETED,
                50,
            )
            last_failure = PlanningFailureCode.PUBLICATION_REJECTED
            while True:
                repeated = budget.repair_attempts > 0
                await _emit(
                    progress_hook,
                    PlanningProgressStage.OPTIMIZE,
                    PlanningProgressState.STARTED,
                    90 if repeated else 50,
                )
                try:
                    optimized = await optimizer.optimize(
                        brief,
                        candidates,
                        draft,
                        evaluated_at=evaluated,
                    )
                except PlanOptimizationError as exc:
                    if exc.code == OptimizationFailureCode.ROUTING_UNAVAILABLE:
                        return _failed(budget, PlanningFailureCode.ROUTING_UNAVAILABLE)
                    last_failure = PlanningFailureCode.ROUTE_INFEASIBLE
                    decision = GateDecision(
                        publishable=False,
                        issues=(
                            CriticIssue(
                                code=exc.code,
                                severity=CriticSeverity.ERROR,
                                item_ids=exc.item_ids,
                                message=exc.code.replace("_", " "),
                            ),
                        ),
                    )
                else:
                    await _emit(
                        progress_hook,
                        PlanningProgressStage.OPTIMIZE,
                        PlanningProgressState.COMPLETED,
                        90 if repeated else 70,
                    )
                    await _emit(
                        progress_hook,
                        PlanningProgressStage.BUDGET,
                        PlanningProgressState.STARTED,
                        90 if repeated else 70,
                    )
                    await _emit(
                        progress_hook,
                        PlanningProgressStage.BUDGET,
                        PlanningProgressState.COMPLETED,
                        90 if repeated else 80,
                    )
                    await _emit(
                        progress_hook,
                        PlanningProgressStage.CRITIQUE,
                        PlanningProgressState.STARTED,
                        90 if repeated else 80,
                    )
                    decision = await gate.evaluate(
                        brief,
                        candidates,
                        optimized,
                        evaluated_at=evaluated,
                    )
                    await _emit(
                        progress_hook,
                        PlanningProgressStage.CRITIQUE,
                        PlanningProgressState.COMPLETED,
                        90,
                    )
                    if decision.publishable:
                        audit = budget.audit()
                        published = PublishedPlanSnapshot(
                            **optimized.model_dump(),
                            published_at=self._clock(),
                            audit=audit,
                        )
                        return PlanningOutcome(
                            status=PlanningStatus.PUBLISHED,
                            plan=published,
                            audit=audit,
                        )
                if budget.repair_attempts >= self._config.agent_critic_repair_attempts:
                    return _failed(budget, last_failure)
                budget.record_repair_attempt()
                await _emit(
                    progress_hook,
                    PlanningProgressStage.REPAIR,
                    PlanningProgressState.STARTED,
                    90,
                )
                draft = await composer.repair(
                    brief,
                    candidates,
                    draft,
                    decision,
                )
                await _emit(
                    progress_hook,
                    PlanningProgressStage.REPAIR,
                    PlanningProgressState.COMPLETED,
                    90,
                )
        except ResearchNeedsInput as exc:
            return PlanningOutcome(
                status=PlanningStatus.NEEDS_INPUT,
                questions=exc.questions,
                audit=budget.audit(),
            )
        except ResearchFailure as exc:
            failure = {
                ResearchFailureCode.DESTINATION_NOT_FOUND: (
                    PlanningFailureCode.DESTINATION_NOT_FOUND
                ),
                ResearchFailureCode.GEOCODING_UNAVAILABLE: (
                    PlanningFailureCode.RESEARCH_UNAVAILABLE
                ),
                ResearchFailureCode.NO_CANDIDATES: PlanningFailureCode.NO_CANDIDATES,
            }.get(exc.code, PlanningFailureCode.RESEARCH_UNAVAILABLE)
            return _failed(budget, failure)
        except AgentBudgetExceeded:
            return _failed(budget, PlanningFailureCode.BUDGET_EXCEEDED)
        except (ComposerValidationError, ValidationError, ValueError):
            return _failed(budget, PlanningFailureCode.INVALID_MODEL_OUTPUT)
        except RuntimeError:
            return _failed(budget, PlanningFailureCode.MODEL_UNAVAILABLE)


def _failed(budget: ExecutionBudget, code: PlanningFailureCode) -> PlanningOutcome:
    return PlanningOutcome(
        status=PlanningStatus.FAILED,
        failure_code=code,
        audit=budget.audit(),
    )


async def _emit(
    hook: PlanningProgressHook | None,
    stage: PlanningProgressStage,
    state: PlanningProgressState,
    progress_percent: int,
) -> None:
    if hook is None:
        return
    event = PlanningProgressEvent(
        stage=stage,
        state=state,
        progress_percent=progress_percent,
    )
    try:
        await hook(event)
    except (PlanningCancelled, asyncio.CancelledError):
        raise
    except Exception as exc:
        raise ProgressHookError("planning progress hook failed") from exc
