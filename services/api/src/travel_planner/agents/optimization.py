"""Provider routing plus deterministic T208/T209 optimization and budgeting."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import date, datetime, time, timezone
from typing import TYPE_CHECKING, TypeVar
from zoneinfo import ZoneInfo

from travel_planner.agents.research import citation_from_source
from travel_planner.agents.schemas import (
    AgentStage,
    BudgetLineSnapshot,
    BudgetSnapshot,
    BudgetStatusSnapshot,
    CandidateSet,
    CategoryTotalSnapshot,
    CostCategorySnapshot,
    DegradationCode,
    DraftConstraint,
    DraftCost,
    DraftDay,
    DraftItem,
    ItineraryDraft,
    OptimizedDay,
    OptimizedItem,
    OptimizedPlan,
    PlaceCandidate,
    PricingBasisSnapshot,
    TravelBrief,
    TravelModeSnapshot,
)
from travel_planner.domains.budgeting import (
    BudgetRequest,
    CostCategory,
    CostEstimate,
    CurrencyDefinition,
    Money,
    MoneyRange,
    PricingBasis,
    calculate_budget,
)
from travel_planner.domains.routing import (
    DayRouteRequest,
    DirectedTravelArc,
    OptimizationStatus,
    RouteStop,
    StopConstraint,
    TimeWindow,
    optimize_day_route,
)
from travel_planner.providers.contracts import (
    GeoPoint,
    ProviderError,
    RouteElementStatus,
    RouteMatrixRequest,
    RouteMatrixResult,
    RouteNotice,
    RouteWaypoint,
    RoutingCapabilities,
    RoutingProvider,
    TravelMode,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from travel_planner.agents.runtime import ExecutionBudget

ResultT = TypeVar("ResultT")


class OptimizationFailureCode(str):
    """Stable safe failures used by the repair loop and terminal mapping."""

    ROUTING_UNAVAILABLE = "routing_unavailable"
    ROUTE_INFEASIBLE = "route_infeasible"
    UNSUPPORTED_MODE = "unsupported_mode"
    INVALID_LOCAL_TIME = "invalid_local_time"


class PlanOptimizationError(RuntimeError):
    """A deterministic optimization failure with bounded affected item IDs."""

    def __init__(self, code: str, *, item_ids: tuple[str, ...] = ()) -> None:
        super().__init__(f"plan optimization failed: {code}")
        self.code = code
        self.item_ids = item_ids


class OptimizationPipeline:
    """Recompute routes, timestamps, and every displayed budget aggregate."""

    def __init__(
        self,
        routing: RoutingProvider,
        budget: ExecutionBudget,
        *,
        contingency_basis_points: int = 1_000,
    ) -> None:
        if not 0 <= contingency_basis_points <= 10_000:
            raise ValueError("contingency_basis_points must be between 0 and 10000")
        self._routing = routing
        self._execution_budget = budget
        self._contingency_basis_points = contingency_basis_points
        self._capabilities: RoutingCapabilities | None = None

    async def optimize(
        self,
        brief: TravelBrief,
        candidates: CandidateSet,
        draft: ItineraryDraft,
        *,
        evaluated_at: datetime,
    ) -> OptimizedPlan:
        """Return a fully recomputed plan or a safe structured failure."""
        if evaluated_at.tzinfo is None or evaluated_at.utcoffset() != timezone.utc.utcoffset(None):
            raise ValueError("evaluated_at must be UTC-aware")
        try:
            capabilities = await self._get_capabilities()
        except (ProviderError, TimeoutError):
            raise PlanOptimizationError(OptimizationFailureCode.ROUTING_UNAVAILABLE) from None
        mode = _select_mode(capabilities)
        place_by_id = {place.place_id: place for place in candidates.places}
        citations = {citation.citation_id: citation for citation in candidates.citations}
        optimized_days: list[OptimizedDay] = []
        warnings = set(candidates.warnings)
        for day in draft.days:
            optimized, matrix = await self._optimize_day(
                brief,
                candidates,
                day,
                place_by_id,
                capabilities,
                mode,
            )
            route_citation = citation_from_source(matrix.source, scopes=("routing",))
            citations[route_citation.citation_id] = route_citation
            optimized_days.append(
                optimized.model_copy(update={"route_citation_ids": (route_citation.citation_id,)})
            )
            if RouteNotice.WALKING_ROUTE_CAUTION in matrix.notices:
                warnings.add(DegradationCode.WALKING_ROUTE_CAUTION)

        budget_snapshot = _calculate_budget_snapshot(
            brief,
            draft,
            evaluated_at=evaluated_at,
            contingency_basis_points=self._contingency_basis_points,
        )
        if budget_snapshot.status is BudgetStatusSnapshot.AT_RISK:
            warnings.add(DegradationCode.BUDGET_AT_RISK)
        return OptimizedPlan(
            trip_id=brief.trip_id,
            trip_revision=brief.trip_revision,
            input_hash=brief.input_hash,
            destination=candidates.destination,
            timezone=brief.timezone,
            start_date=brief.start_date,
            end_date=brief.end_date,
            summary=draft.summary,
            days=tuple(optimized_days),
            weather=candidates.weather,
            budget=budget_snapshot,
            citations=tuple(citations.values()),
            warnings=tuple(code for code in DegradationCode if code in warnings),
        )

    async def _get_capabilities(self) -> RoutingCapabilities:
        if self._capabilities is None:
            self._capabilities = await self._with_retries(self._routing.get_capabilities)
        return self._capabilities

    async def _optimize_day(
        self,
        brief: TravelBrief,
        candidates: CandidateSet,
        day: DraftDay,
        place_by_id: dict[str, PlaceCandidate],
        capabilities: RoutingCapabilities,
        mode: TravelMode,
    ) -> tuple[OptimizedDay, RouteMatrixResult]:
        waypoints, location_by_place = _waypoints(candidates, day)
        if (
            len(waypoints) > capabilities.max_origins
            or len(waypoints) > capabilities.max_destinations
            or len(waypoints) * len(waypoints) > capabilities.max_elements
        ):
            raise PlanOptimizationError(
                OptimizationFailureCode.ROUTE_INFEASIBLE,
                item_ids=tuple(item.item_id for item in day.items),
            )
        day_start = _local_to_utc(day.local_date, day.day_start_local, brief.timezone)
        day_end = _local_to_utc(day.local_date, day.day_end_local, brief.timezone)
        request = RouteMatrixRequest(
            origins=waypoints,
            destinations=waypoints,
            mode=mode,
            departure_at=day_start,
            locale=brief.locale,
        )
        try:
            matrix = await self._with_retries(lambda: self._routing.compute_route_matrix(request))
        except (ProviderError, TimeoutError):
            raise PlanOptimizationError(OptimizationFailureCode.ROUTING_UNAVAILABLE) from None
        stops = tuple(
            _route_stop(item, day.local_date, brief.timezone, location_by_place[item.place_id])
            for item in day.items
        )
        route_request = DayRouteRequest(
            day_start_at=day_start,
            day_end_at=day_end,
            start_location_id="base",
            end_location_id="base",
            stops=stops,
            travel_arcs=_travel_arcs(matrix),
        )
        result = optimize_day_route(route_request)
        if result.status is OptimizationStatus.INFEASIBLE:
            raise PlanOptimizationError(
                OptimizationFailureCode.ROUTE_INFEASIBLE,
                item_ids=tuple(
                    issue.item_id for issue in result.issues if issue.item_id is not None
                ),
            )
        draft_by_id = {item.item_id: item for item in day.items}
        optimized_items: list[OptimizedItem] = []
        for scheduled in result.scheduled_stops:
            draft_item = draft_by_id[scheduled.item_id]
            place = place_by_id[draft_item.place_id]
            optimized_items.append(
                OptimizedItem(
                    item_id=draft_item.item_id,
                    place_id=place.place_id,
                    title=place.name_display,
                    location=place.location,
                    local_date=day.local_date,
                    starts_at=scheduled.starts_at,
                    ends_at=scheduled.ends_at,
                    travel_from_previous_seconds=scheduled.travel_from_previous_seconds,
                    wait_before_start_seconds=scheduled.wait_before_start_seconds,
                    rationale=draft_item.rationale,
                    citation_ids=draft_item.citation_ids,
                    cost_ids=tuple(cost.cost_id for cost in draft_item.costs),
                )
            )
        if (
            result.total_travel_seconds is None
            or result.total_wait_seconds is None
            or result.finishes_at is None
        ):  # pragma: no cover - optimizer result invariant
            raise RuntimeError("optimized route omitted required totals")
        return (
            OptimizedDay(
                local_date=day.local_date,
                travel_mode=TravelModeSnapshot(mode.value),
                items=tuple(optimized_items),
                total_travel_seconds=result.total_travel_seconds,
                total_wait_seconds=result.total_wait_seconds,
                finishes_at=result.finishes_at,
                route_citation_ids=("src_000000000000000000000000",),
            ),
            matrix,
        )

    async def _with_retries(
        self,
        operation: Callable[[], Awaitable[ResultT]],
    ) -> ResultT:
        last_error: ProviderError | TimeoutError | None = None
        for attempt in range(self._execution_budget.config.agent_provider_max_attempts):
            try:
                return await self._execution_budget.run_tool(AgentStage.OPTIMIZER, operation)
            except ProviderError as exc:
                last_error = exc
                if not exc.retryable:
                    raise
            except TimeoutError as exc:
                last_error = exc
            if attempt + 1 < self._execution_budget.config.agent_provider_max_attempts:
                await asyncio.sleep(0)
        if last_error is None:  # pragma: no cover - attempts has a strict minimum of one
            raise RuntimeError("provider retry loop did not run")
        raise last_error


def _select_mode(capabilities: RoutingCapabilities) -> TravelMode:
    for preferred in (TravelMode.TRANSIT, TravelMode.WALKING, TravelMode.DRIVING):
        if preferred in capabilities.supported_modes:
            return preferred
    raise PlanOptimizationError(OptimizationFailureCode.UNSUPPORTED_MODE)


def _waypoints(
    candidates: CandidateSet,
    day: DraftDay,
) -> tuple[tuple[RouteWaypoint, ...], dict[str, str]]:
    place_by_id = {place.place_id: place for place in candidates.places}
    ordered_place_ids = tuple(dict.fromkeys(item.place_id for item in day.items))
    location_by_place = {
        place_id: f"p_{hashlib.sha256(place_id.encode('utf-8')).hexdigest()[:16]}"
        for place_id in ordered_place_ids
    }
    values = [
        RouteWaypoint(
            waypoint_id="base",
            location=GeoPoint(
                latitude=candidates.destination.location.latitude,
                longitude=candidates.destination.location.longitude,
            ),
        )
    ]
    values.extend(
        RouteWaypoint(
            waypoint_id=location_by_place[place_id],
            location=GeoPoint(
                latitude=place_by_id[place_id].location.latitude,
                longitude=place_by_id[place_id].location.longitude,
            ),
        )
        for place_id in ordered_place_ids
    )
    return tuple(values), location_by_place


def _route_stop(
    item: DraftItem,
    local_date: date,
    timezone_name: str,
    location_id: str,
) -> RouteStop:
    constraint = StopConstraint(item.constraint.value)
    appointment_window: TimeWindow | None = None
    fixed_start: datetime | None = None
    if item.constraint is DraftConstraint.APPOINTMENT:
        if item.appointment_start_local is None or item.appointment_end_local is None:
            raise ValueError("appointment fields are required")
        appointment_window = TimeWindow(
            start_at=_local_to_utc(
                local_date,
                item.appointment_start_local,
                timezone_name,
            ),
            end_at=_local_to_utc(local_date, item.appointment_end_local, timezone_name),
        )
    elif item.constraint is DraftConstraint.LOCKED:
        if item.fixed_start_local is None:
            raise ValueError("locked start is required")
        fixed_start = _local_to_utc(local_date, item.fixed_start_local, timezone_name)
    return RouteStop(
        item_id=item.item_id,
        location_id=location_id,
        duration_seconds=item.duration_minutes * 60,
        constraint=constraint,
        appointment_window=appointment_window,
        fixed_start_at=fixed_start,
    )


def _local_to_utc(local_date: date, local_time: time, timezone_name: str) -> datetime:
    zone = ZoneInfo(timezone_name)
    local = datetime.combine(local_date, local_time, tzinfo=zone)
    utc = local.astimezone(timezone.utc)
    round_trip = utc.astimezone(zone)
    if round_trip.replace(tzinfo=None) != local.replace(tzinfo=None):
        raise PlanOptimizationError(OptimizationFailureCode.INVALID_LOCAL_TIME)
    return utc.replace(microsecond=0)


def _travel_arcs(matrix: RouteMatrixResult) -> tuple[DirectedTravelArc, ...]:
    arcs: list[DirectedTravelArc] = []
    for element in matrix.elements:
        if element.origin_id == element.destination_id:
            arcs.append(
                DirectedTravelArc(
                    origin_location_id=element.origin_id,
                    destination_location_id=element.destination_id,
                    duration_seconds=0,
                )
            )
        elif (
            element.status is RouteElementStatus.ROUTE_FOUND
            and element.duration_seconds is not None
        ):
            arcs.append(
                DirectedTravelArc(
                    origin_location_id=element.origin_id,
                    destination_location_id=element.destination_id,
                    duration_seconds=element.duration_seconds,
                )
            )
    return tuple(arcs)


def _calculate_budget_snapshot(
    brief: TravelBrief,
    draft: ItineraryDraft,
    *,
    evaluated_at: datetime,
    contingency_basis_points: int,
) -> BudgetSnapshot:
    costs = tuple(cost for day in draft.days for item in day.items for cost in item.costs)
    assumptions = {cost.cost_id: cost.assumption for cost in costs}
    required_categories = {
        CostCategorySnapshot.FOOD,
        CostCategorySnapshot.LOCAL_TRANSPORT,
    }
    if brief.end_date > brief.start_date:
        required_categories.add(CostCategorySnapshot.ACCOMMODATION)
    present_categories = {cost.category for cost in costs}
    missing_categories = tuple(
        category
        for category in CostCategorySnapshot
        if category in required_categories - present_categories
    )
    request = BudgetRequest(
        budget=Money(
            currency=brief.budget.currency,
            amount_minor=brief.budget.amount_minor,
        ),
        party_size=brief.party_size,
        night_count=(brief.end_date - brief.start_date).days,
        items=tuple(_cost_estimate(cost) for cost in costs),
        currencies=(
            CurrencyDefinition(
                currency=brief.budget.currency,
                minor_unit_exponent=brief.budget.minor_unit_exponent,
            ),
        ),
        exchange_rates=(),
        evaluated_at=evaluated_at,
        contingency_basis_points=contingency_basis_points,
    )
    result = calculate_budget(request)
    lines = tuple(
        BudgetLineSnapshot(
            cost_id=line.item_id,
            category=CostCategorySnapshot(line.category.value),
            pricing_basis=PricingBasisSnapshot(line.pricing_basis.value),
            multiplier=line.multiplier,
            lower_minor=line.converted_total.lower_minor,
            upper_minor=line.converted_total.upper_minor,
            currency=line.converted_total.currency,
            assumption=assumptions[line.item_id],
        )
        for line in result.lines
    )
    category_totals = tuple(
        CategoryTotalSnapshot(
            category=CostCategorySnapshot(total.category.value),
            lower_minor=total.amount.lower_minor,
            upper_minor=total.amount.upper_minor,
        )
        for total in result.category_totals
    )
    engine_issues = tuple(
        ":".join(
            part
            for part in (
                issue.scope.value,
                issue.code.value,
                issue.item_id,
                issue.source_currency,
            )
            if part is not None
        )
        for issue in result.issues
    )
    coverage_issues = tuple(
        f"required_category_missing:{category.value}" for category in missing_categories
    )
    issues = (*engine_issues, *coverage_issues)
    complete = not issues
    return BudgetSnapshot(
        currency=brief.budget.currency,
        budget_minor=brief.budget.amount_minor,
        status=(
            BudgetStatusSnapshot(result.status.value)
            if complete and result.status is not None
            else None
        ),
        lines=lines,
        category_totals=category_totals,
        subtotal_lower_minor=(
            result.subtotal.lower_minor if complete and result.subtotal else None
        ),
        subtotal_upper_minor=(
            result.subtotal.upper_minor if complete and result.subtotal else None
        ),
        contingency_lower_minor=(
            result.contingency.lower_minor if complete and result.contingency else None
        ),
        contingency_upper_minor=(
            result.contingency.upper_minor if complete and result.contingency else None
        ),
        total_lower_minor=result.total.lower_minor if complete and result.total else None,
        total_upper_minor=result.total.upper_minor if complete and result.total else None,
        issues=issues,
    )


def _cost_estimate(cost: DraftCost) -> CostEstimate:
    return CostEstimate(
        item_id=cost.cost_id,
        category=CostCategory(cost.category.value),
        pricing_basis=PricingBasis(cost.pricing_basis.value),
        unit_price=MoneyRange(
            currency=cost.currency,
            lower_minor=cost.lower_minor,
            upper_minor=cost.upper_minor,
        ),
        occurrences=cost.occurrences,
    )
