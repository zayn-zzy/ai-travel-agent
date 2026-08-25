"""Deterministic, provider-neutral optimization for one small itinerary day."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import TypeVar

MAX_STOPS_PER_DAY = 10
MAX_LOCAL_IMPROVEMENT_PASSES = 12
MAX_IDENTIFIER_LENGTH = 64
MAX_STOP_DURATION_SECONDS = 24 * 60 * 60
MAX_TRAVEL_DURATION_SECONDS = 24 * 60 * 60


class StopConstraint(str, Enum):
    """Scheduling rule attached to one required itinerary stop."""

    FLEXIBLE = "flexible"
    APPOINTMENT = "appointment"
    LOCKED = "locked"


class OptimizationStatus(str, Enum):
    """Whether every required stop could be placed without guessing facts."""

    OPTIMIZED = "optimized"
    INFEASIBLE = "infeasible"


class InfeasibilityCode(str, Enum):
    """Stable hard-constraint failures returned by the optimizer."""

    MISSING_TRAVEL_ARC = "missing_travel_arc"
    LOCKED_START_MISSED = "locked_start_missed"
    APPOINTMENT_WINDOW_MISSED = "appointment_window_missed"
    DAY_END_EXCEEDED = "day_end_exceeded"


def _utc_datetime(value: datetime, *, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    try:
        normalized = value.astimezone(timezone.utc)
        round_trip = normalized.astimezone(value.tzinfo)
    except (OverflowError, ValueError):
        raise ValueError(f"{field_name} must be a real timezone wall time") from None
    if (
        round_trip.replace(tzinfo=None) != value.replace(tzinfo=None)
        or round_trip.fold != value.fold
    ):
        raise ValueError(f"{field_name} must be a real timezone wall time")
    if normalized.microsecond != 0:
        raise ValueError(f"{field_name} must use whole-second precision")
    return normalized


def _identifier(value: str, *, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")
    normalized = value.strip()
    if not normalized or len(normalized) > MAX_IDENTIFIER_LENGTH:
        raise ValueError(
            f"{field_name} must contain 1 to {MAX_IDENTIFIER_LENGTH} non-whitespace characters"
        )
    if normalized != value:
        raise ValueError(f"{field_name} cannot have surrounding whitespace")
    return normalized


def _strict_non_negative_seconds(value: int, *, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


@dataclass(frozen=True, slots=True)
class TimeWindow:
    """Absolute interval in which an appointment visit must fully fit."""

    start_at: datetime
    end_at: datetime

    def __post_init__(self) -> None:
        start_at = _utc_datetime(self.start_at, field_name="start_at")
        end_at = _utc_datetime(self.end_at, field_name="end_at")
        if end_at <= start_at:
            raise ValueError("time window end_at must be after start_at")
        object.__setattr__(self, "start_at", start_at)
        object.__setattr__(self, "end_at", end_at)


@dataclass(frozen=True, slots=True)
class RouteStop:
    """One mandatory visit and its provider-independent hard constraints."""

    item_id: str
    location_id: str
    duration_seconds: int
    constraint: StopConstraint = StopConstraint.FLEXIBLE
    appointment_window: TimeWindow | None = None
    fixed_start_at: datetime | None = None

    def __post_init__(self) -> None:
        _identifier(self.item_id, field_name="item_id")
        _identifier(self.location_id, field_name="location_id")
        duration_seconds = _strict_non_negative_seconds(
            self.duration_seconds,
            field_name="duration_seconds",
        )
        if duration_seconds == 0 or duration_seconds > MAX_STOP_DURATION_SECONDS:
            raise ValueError(f"duration_seconds must be between 1 and {MAX_STOP_DURATION_SECONDS}")
        if not isinstance(self.constraint, StopConstraint):
            raise ValueError("constraint must be a StopConstraint")

        fixed_start_at = self.fixed_start_at
        if fixed_start_at is not None:
            fixed_start_at = _utc_datetime(fixed_start_at, field_name="fixed_start_at")
            object.__setattr__(self, "fixed_start_at", fixed_start_at)

        if self.constraint is StopConstraint.FLEXIBLE:
            if self.appointment_window is not None or fixed_start_at is not None:
                raise ValueError("flexible stops cannot define a window or fixed start")
        elif self.constraint is StopConstraint.APPOINTMENT:
            if self.appointment_window is None or fixed_start_at is not None:
                raise ValueError("appointment stops require only an appointment window")
        elif self.appointment_window is not None or fixed_start_at is None:
            raise ValueError("locked stops require only a fixed start")


@dataclass(frozen=True, slots=True)
class DirectedTravelArc:
    """Known travel time for one direction between two normalized locations."""

    origin_location_id: str
    destination_location_id: str
    duration_seconds: int

    def __post_init__(self) -> None:
        _identifier(self.origin_location_id, field_name="origin_location_id")
        _identifier(self.destination_location_id, field_name="destination_location_id")
        duration_seconds = _strict_non_negative_seconds(
            self.duration_seconds,
            field_name="duration_seconds",
        )
        if duration_seconds > MAX_TRAVEL_DURATION_SECONDS:
            raise ValueError(f"duration_seconds cannot exceed {MAX_TRAVEL_DURATION_SECONDS}")
        if self.origin_location_id == self.destination_location_id and duration_seconds != 0:
            raise ValueError("same-location travel arcs must have zero duration")


@dataclass(frozen=True, slots=True)
class DayRouteRequest:
    """A bounded day, its required visits, and all known directed travel facts."""

    day_start_at: datetime
    day_end_at: datetime
    start_location_id: str
    end_location_id: str
    stops: tuple[RouteStop, ...]
    travel_arcs: tuple[DirectedTravelArc, ...]

    def __post_init__(self) -> None:
        day_start_at = _utc_datetime(self.day_start_at, field_name="day_start_at")
        day_end_at = _utc_datetime(self.day_end_at, field_name="day_end_at")
        if day_end_at <= day_start_at:
            raise ValueError("day_end_at must be after day_start_at")
        object.__setattr__(self, "day_start_at", day_start_at)
        object.__setattr__(self, "day_end_at", day_end_at)

        _identifier(self.start_location_id, field_name="start_location_id")
        _identifier(self.end_location_id, field_name="end_location_id")
        if not isinstance(self.stops, tuple):
            raise ValueError("stops must be an immutable tuple")
        if not isinstance(self.travel_arcs, tuple):
            raise ValueError("travel_arcs must be an immutable tuple")
        if len(self.stops) > MAX_STOPS_PER_DAY:
            raise ValueError(f"a day cannot contain more than {MAX_STOPS_PER_DAY} stops")

        item_ids = [stop.item_id for stop in self.stops]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("stop item IDs must be unique within a day")

        known_locations = {
            self.start_location_id,
            self.end_location_id,
            *(stop.location_id for stop in self.stops),
        }
        arc_pairs = [
            (arc.origin_location_id, arc.destination_location_id) for arc in self.travel_arcs
        ]
        if len(set(arc_pairs)) != len(arc_pairs):
            raise ValueError("directed travel arc pairs must be unique")
        unknown_locations = {
            location_id
            for arc in self.travel_arcs
            for location_id in (arc.origin_location_id, arc.destination_location_id)
            if location_id not in known_locations
        }
        if unknown_locations:
            raise ValueError("travel arcs can reference only request locations")


@dataclass(frozen=True, slots=True)
class OptimizationIssue:
    """One stable, machine-readable explanation for an infeasible route."""

    code: InfeasibilityCode
    item_id: str | None = None
    origin_location_id: str | None = None
    destination_location_id: str | None = None


@dataclass(frozen=True, slots=True)
class ScheduledStop:
    """One visit placed at an exact UTC time in the optimized route."""

    item_id: str
    location_id: str
    constraint: StopConstraint
    arrival_at: datetime
    starts_at: datetime
    ends_at: datetime
    travel_from_previous_seconds: int
    wait_before_start_seconds: int


@dataclass(frozen=True, slots=True)
class DayRouteResult:
    """A complete optimized schedule or an explicit hard-constraint failure."""

    status: OptimizationStatus
    scheduled_stops: tuple[ScheduledStop, ...]
    total_travel_seconds: int | None
    total_wait_seconds: int | None
    finishes_at: datetime | None
    issues: tuple[OptimizationIssue, ...]

    def __post_init__(self) -> None:
        if self.status is OptimizationStatus.OPTIMIZED:
            if (
                self.total_travel_seconds is None
                or self.total_wait_seconds is None
                or self.finishes_at is None
                or self.issues
            ):
                raise ValueError("optimized results require totals and cannot contain issues")
        elif (
            self.scheduled_stops
            or self.total_travel_seconds is not None
            or self.total_wait_seconds is not None
            or self.finishes_at is not None
            or not self.issues
        ):
            raise ValueError("infeasible results require issues and cannot contain a schedule")

    @property
    def ordered_item_ids(self) -> tuple[str, ...]:
        """Return the deterministic visit order without duplicating stored state."""
        return tuple(stop.item_id for stop in self.scheduled_stops)


@dataclass(frozen=True, slots=True)
class _ScheduleAttempt:
    scheduled_stops: tuple[ScheduledStop, ...]
    total_travel_seconds: int
    total_wait_seconds: int
    finishes_at: datetime | None
    issue: OptimizationIssue | None


T = TypeVar("T")


def _required(value: T | None) -> T:
    if value is None:  # pragma: no cover - guarded by RouteStop invariants
        raise RuntimeError("required constraint value is missing")
    return value


def optimize_day_route(request: DayRouteRequest) -> DayRouteResult:
    """Build a deterministic feasible order, then improve it with bounded local search."""
    arc_durations = {
        (arc.origin_location_id, arc.destination_location_id): arc.duration_seconds
        for arc in request.travel_arcs
    }
    locked_stops = sorted(
        (stop for stop in request.stops if stop.constraint is StopConstraint.LOCKED),
        key=lambda stop: (_required(stop.fixed_start_at), stop.item_id),
    )
    unplaced_stops = sorted(
        (stop for stop in request.stops if stop.constraint is not StopConstraint.LOCKED),
        key=_constraint_priority,
    )

    route = tuple(locked_stops)
    for stop_index, stop in enumerate(unplaced_stops):
        feasible_insertions: list[tuple[tuple[RouteStop, ...], _ScheduleAttempt]] = []
        failed_insertions: list[tuple[tuple[RouteStop, ...], _ScheduleAttempt]] = []
        for index in range(len(route) + 1):
            candidate = (*route[:index], stop, *route[index:])
            attempt = _schedule(
                request,
                candidate,
                arc_durations,
                require_return=len(candidate) == len(request.stops),
            )
            if attempt.issue is None:
                feasible_insertions.append((candidate, attempt))
            else:
                failed_insertions.append((candidate, attempt))

        if not feasible_insertions:
            missing_arc_insertions = [
                candidate
                for candidate in failed_insertions
                if _required(candidate[1].issue).code is InfeasibilityCode.MISSING_TRAVEL_ARC
            ]
            has_future_bridge_candidate = stop_index < len(unplaced_stops) - 1
            if has_future_bridge_candidate and missing_arc_insertions:
                route, _ = min(
                    missing_arc_insertions,
                    key=_provisional_insertion_key,
                )
                continue
            return _infeasible_result(_best_failure(failed_insertions))
        route, _ = min(feasible_insertions, key=_insertion_key)

    attempt = _schedule(request, route, arc_durations)
    if attempt.issue is not None:
        return _infeasible_result(attempt)

    route, attempt = _improve_route(request, route, attempt, arc_durations)
    return DayRouteResult(
        status=OptimizationStatus.OPTIMIZED,
        scheduled_stops=attempt.scheduled_stops,
        total_travel_seconds=attempt.total_travel_seconds,
        total_wait_seconds=attempt.total_wait_seconds,
        finishes_at=_required(attempt.finishes_at),
        issues=(),
    )


def _constraint_priority(stop: RouteStop) -> tuple[object, ...]:
    if stop.constraint is StopConstraint.APPOINTMENT:
        window = _required(stop.appointment_window)
        return (0, window.end_at, window.start_at, stop.item_id)
    return (1, datetime.max.replace(tzinfo=timezone.utc), stop.item_id)


def _schedule(
    request: DayRouteRequest,
    route: tuple[RouteStop, ...],
    arc_durations: dict[tuple[str, str], int],
    *,
    require_return: bool = True,
) -> _ScheduleAttempt:
    current_at = request.day_start_at
    previous_location_id = request.start_location_id
    scheduled_stops: list[ScheduledStop] = []
    total_travel_seconds = 0
    total_wait_seconds = 0

    for stop in route:
        travel_seconds = _travel_seconds(
            previous_location_id,
            stop.location_id,
            arc_durations,
        )
        if travel_seconds is None:
            return _failed_attempt(
                scheduled_stops,
                total_travel_seconds,
                total_wait_seconds,
                OptimizationIssue(
                    code=InfeasibilityCode.MISSING_TRAVEL_ARC,
                    item_id=stop.item_id,
                    origin_location_id=previous_location_id,
                    destination_location_id=stop.location_id,
                ),
            )

        arrival_at = _add_seconds(current_at, travel_seconds)
        if arrival_at is None:
            return _failed_attempt(
                scheduled_stops,
                total_travel_seconds + travel_seconds,
                total_wait_seconds,
                OptimizationIssue(
                    code=InfeasibilityCode.DAY_END_EXCEEDED,
                    item_id=stop.item_id,
                    origin_location_id=previous_location_id,
                    destination_location_id=stop.location_id,
                ),
            )
        starts_at = arrival_at
        if stop.constraint is StopConstraint.LOCKED:
            starts_at = _required(stop.fixed_start_at)
            if arrival_at > starts_at:
                return _failed_attempt(
                    scheduled_stops,
                    total_travel_seconds + travel_seconds,
                    total_wait_seconds,
                    OptimizationIssue(
                        code=InfeasibilityCode.LOCKED_START_MISSED,
                        item_id=stop.item_id,
                        origin_location_id=previous_location_id,
                        destination_location_id=stop.location_id,
                    ),
                )
        elif stop.constraint is StopConstraint.APPOINTMENT:
            window = _required(stop.appointment_window)
            starts_at = max(arrival_at, window.start_at)
            appointment_end = _add_seconds(starts_at, stop.duration_seconds)
            if appointment_end is None or appointment_end > window.end_at:
                return _failed_attempt(
                    scheduled_stops,
                    total_travel_seconds + travel_seconds,
                    total_wait_seconds,
                    OptimizationIssue(
                        code=InfeasibilityCode.APPOINTMENT_WINDOW_MISSED,
                        item_id=stop.item_id,
                        origin_location_id=previous_location_id,
                        destination_location_id=stop.location_id,
                    ),
                )

        ends_at = _add_seconds(starts_at, stop.duration_seconds)
        if ends_at is None or ends_at > request.day_end_at:
            return _failed_attempt(
                scheduled_stops,
                total_travel_seconds + travel_seconds,
                total_wait_seconds,
                OptimizationIssue(
                    code=InfeasibilityCode.DAY_END_EXCEEDED,
                    item_id=stop.item_id,
                    origin_location_id=previous_location_id,
                    destination_location_id=stop.location_id,
                ),
            )

        wait_seconds = int((starts_at - arrival_at).total_seconds())
        scheduled_stops.append(
            ScheduledStop(
                item_id=stop.item_id,
                location_id=stop.location_id,
                constraint=stop.constraint,
                arrival_at=arrival_at,
                starts_at=starts_at,
                ends_at=ends_at,
                travel_from_previous_seconds=travel_seconds,
                wait_before_start_seconds=wait_seconds,
            )
        )
        total_travel_seconds += travel_seconds
        total_wait_seconds += wait_seconds
        current_at = ends_at
        previous_location_id = stop.location_id

    if not require_return:
        optional_return = _travel_seconds(
            previous_location_id,
            request.end_location_id,
            arc_durations,
        )
        optional_finish = (
            _add_seconds(current_at, optional_return) if optional_return is not None else None
        )
        return _ScheduleAttempt(
            scheduled_stops=tuple(scheduled_stops),
            total_travel_seconds=(
                total_travel_seconds + optional_return
                if optional_return is not None and optional_finish is not None
                else total_travel_seconds
            ),
            total_wait_seconds=total_wait_seconds,
            finishes_at=optional_finish or current_at,
            issue=None,
        )

    final_travel_seconds = _travel_seconds(
        previous_location_id,
        request.end_location_id,
        arc_durations,
    )
    if final_travel_seconds is None:
        return _failed_attempt(
            scheduled_stops,
            total_travel_seconds,
            total_wait_seconds,
            OptimizationIssue(
                code=InfeasibilityCode.MISSING_TRAVEL_ARC,
                origin_location_id=previous_location_id,
                destination_location_id=request.end_location_id,
            ),
        )

    finishes_at = _add_seconds(current_at, final_travel_seconds)
    if finishes_at is None or finishes_at > request.day_end_at:
        return _failed_attempt(
            scheduled_stops,
            total_travel_seconds + final_travel_seconds,
            total_wait_seconds,
            OptimizationIssue(
                code=InfeasibilityCode.DAY_END_EXCEEDED,
                origin_location_id=previous_location_id,
                destination_location_id=request.end_location_id,
            ),
        )
    return _ScheduleAttempt(
        scheduled_stops=tuple(scheduled_stops),
        total_travel_seconds=total_travel_seconds + final_travel_seconds,
        total_wait_seconds=total_wait_seconds,
        finishes_at=finishes_at,
        issue=None,
    )


def _travel_seconds(
    origin_location_id: str,
    destination_location_id: str,
    arc_durations: dict[tuple[str, str], int],
) -> int | None:
    if origin_location_id == destination_location_id:
        return 0
    return arc_durations.get((origin_location_id, destination_location_id))


def _add_seconds(value: datetime, seconds: int) -> datetime | None:
    try:
        return value + timedelta(seconds=seconds)
    except OverflowError:
        return None


def _failed_attempt(
    scheduled_stops: list[ScheduledStop],
    total_travel_seconds: int,
    total_wait_seconds: int,
    issue: OptimizationIssue,
) -> _ScheduleAttempt:
    return _ScheduleAttempt(
        scheduled_stops=tuple(scheduled_stops),
        total_travel_seconds=total_travel_seconds,
        total_wait_seconds=total_wait_seconds,
        finishes_at=None,
        issue=issue,
    )


def _insertion_key(
    candidate: tuple[tuple[RouteStop, ...], _ScheduleAttempt],
) -> tuple[int, int, tuple[str, ...]]:
    route, attempt = candidate
    return (
        attempt.total_travel_seconds,
        attempt.total_wait_seconds,
        tuple(stop.item_id for stop in route),
    )


def _provisional_insertion_key(
    candidate: tuple[tuple[RouteStop, ...], _ScheduleAttempt],
) -> tuple[int, int, int, tuple[str, ...]]:
    """Choose the partial order that leaves the latest missing arc to bridge."""
    route, attempt = candidate
    return (
        -len(attempt.scheduled_stops),
        attempt.total_travel_seconds,
        attempt.total_wait_seconds,
        tuple(stop.item_id for stop in route),
    )


_ISSUE_PRIORITY = {
    InfeasibilityCode.MISSING_TRAVEL_ARC: 0,
    InfeasibilityCode.LOCKED_START_MISSED: 1,
    InfeasibilityCode.APPOINTMENT_WINDOW_MISSED: 2,
    InfeasibilityCode.DAY_END_EXCEEDED: 3,
}


def _best_failure(
    failures: list[tuple[tuple[RouteStop, ...], _ScheduleAttempt]],
) -> _ScheduleAttempt:
    if not failures:  # pragma: no cover - every attempted schedule has one outcome
        raise RuntimeError("at least one failed schedule is required")

    def key(
        candidate: tuple[tuple[RouteStop, ...], _ScheduleAttempt],
    ) -> tuple[int, int, str, str, str, tuple[str, ...]]:
        route, attempt = candidate
        issue = _required(attempt.issue)
        return (
            -len(attempt.scheduled_stops),
            _ISSUE_PRIORITY[issue.code],
            issue.item_id or "",
            issue.origin_location_id or "",
            issue.destination_location_id or "",
            tuple(stop.item_id for stop in route),
        )

    return min(failures, key=key)[1]


def _infeasible_result(attempt: _ScheduleAttempt) -> DayRouteResult:
    return DayRouteResult(
        status=OptimizationStatus.INFEASIBLE,
        scheduled_stops=(),
        total_travel_seconds=None,
        total_wait_seconds=None,
        finishes_at=None,
        issues=(_required(attempt.issue),),
    )


def _improve_route(
    request: DayRouteRequest,
    route: tuple[RouteStop, ...],
    attempt: _ScheduleAttempt,
    arc_durations: dict[tuple[str, str], int],
) -> tuple[tuple[RouteStop, ...], _ScheduleAttempt]:
    for _ in range(MAX_LOCAL_IMPROVEMENT_PASSES):
        current_objective = (attempt.total_travel_seconds, attempt.total_wait_seconds)
        improvements: list[tuple[tuple[RouteStop, ...], _ScheduleAttempt]] = []
        for candidate_route in _neighbor_routes(route):
            candidate_attempt = _schedule(request, candidate_route, arc_durations)
            candidate_objective = (
                candidate_attempt.total_travel_seconds,
                candidate_attempt.total_wait_seconds,
            )
            if candidate_attempt.issue is None and candidate_objective < current_objective:
                improvements.append((candidate_route, candidate_attempt))
        if not improvements:
            break
        route, attempt = min(improvements, key=_insertion_key)
    return route, attempt


def _neighbor_routes(route: tuple[RouteStop, ...]) -> tuple[tuple[RouteStop, ...], ...]:
    candidates: dict[tuple[str, ...], tuple[RouteStop, ...]] = {}
    for left in range(len(route)):
        if route[left].constraint is StopConstraint.LOCKED:
            continue
        for right in range(left + 1, len(route)):
            if route[right].constraint is StopConstraint.LOCKED:
                continue
            swapped = list(route)
            swapped[left], swapped[right] = swapped[right], swapped[left]
            candidate = tuple(swapped)
            candidates[tuple(stop.item_id for stop in candidate)] = candidate

    for left in range(len(route)):
        for right in range(left + 1, len(route)):
            segment = route[left : right + 1]
            if any(stop.constraint is StopConstraint.LOCKED for stop in segment):
                continue
            candidate = (*route[:left], *reversed(segment), *route[right + 1 :])
            candidates[tuple(stop.item_id for stop in candidate)] = candidate

    current_ids = tuple(stop.item_id for stop in route)
    candidates.pop(current_ids, None)
    return tuple(candidates[item_ids] for item_ids in sorted(candidates))
