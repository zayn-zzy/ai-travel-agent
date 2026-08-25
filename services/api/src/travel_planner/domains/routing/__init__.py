"""Provider-independent route optimization domain boundary."""

from travel_planner.domains.routing.optimizer import (
    MAX_LOCAL_IMPROVEMENT_PASSES,
    MAX_STOPS_PER_DAY,
    MAX_TRAVEL_DURATION_SECONDS,
    DayRouteRequest,
    DayRouteResult,
    DirectedTravelArc,
    InfeasibilityCode,
    OptimizationIssue,
    OptimizationStatus,
    RouteStop,
    ScheduledStop,
    StopConstraint,
    TimeWindow,
    optimize_day_route,
)

__all__ = [
    "MAX_LOCAL_IMPROVEMENT_PASSES",
    "MAX_STOPS_PER_DAY",
    "MAX_TRAVEL_DURATION_SECONDS",
    "DayRouteRequest",
    "DayRouteResult",
    "DirectedTravelArc",
    "InfeasibilityCode",
    "OptimizationIssue",
    "OptimizationStatus",
    "RouteStop",
    "ScheduledStop",
    "StopConstraint",
    "TimeWindow",
    "optimize_day_route",
]
