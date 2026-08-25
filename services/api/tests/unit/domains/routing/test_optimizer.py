"""Tests for deterministic, provider-independent day-route optimization."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from travel_planner.domains.routing import (
    MAX_STOPS_PER_DAY,
    MAX_TRAVEL_DURATION_SECONDS,
    DayRouteRequest,
    DirectedTravelArc,
    InfeasibilityCode,
    OptimizationStatus,
    RouteStop,
    StopConstraint,
    TimeWindow,
    optimize_day_route,
)

DAY = datetime(2026, 9, 8, 0, 0, tzinfo=timezone.utc)


def at(hour: int, minute: int = 0) -> datetime:
    """Return a whole-second UTC timestamp on the shared test day."""
    return DAY + timedelta(hours=hour, minutes=minute)


def arc(origin: str, destination: str, seconds: int) -> DirectedTravelArc:
    return DirectedTravelArc(
        origin_location_id=origin,
        destination_location_id=destination,
        duration_seconds=seconds,
    )


def complete_arcs(
    locations: tuple[str, ...],
    *,
    default_seconds: int,
    overrides: dict[tuple[str, str], int] | None = None,
) -> tuple[DirectedTravelArc, ...]:
    values = overrides or {}
    return tuple(
        arc(origin, destination, values.get((origin, destination), default_seconds))
        for origin in locations
        for destination in locations
        if origin != destination
    )


def request(
    *,
    stops: tuple[RouteStop, ...],
    travel_arcs: tuple[DirectedTravelArc, ...],
    start_location_id: str = "hotel",
    end_location_id: str = "hotel",
    day_start_at: datetime | None = None,
    day_end_at: datetime | None = None,
) -> DayRouteRequest:
    return DayRouteRequest(
        day_start_at=day_start_at or at(9),
        day_end_at=day_end_at or at(18),
        start_location_id=start_location_id,
        end_location_id=end_location_id,
        stops=stops,
        travel_arcs=travel_arcs,
    )


def flexible(item_id: str, location_id: str, duration_seconds: int = 1800) -> RouteStop:
    return RouteStop(
        item_id=item_id,
        location_id=location_id,
        duration_seconds=duration_seconds,
    )


def test_fixed_input_has_stable_cheapest_route_independent_of_tuple_order() -> None:
    stops = (
        flexible("charlie", "c"),
        flexible("alpha", "a"),
        flexible("bravo", "b"),
    )
    travel_arcs = complete_arcs(
        ("hotel", "a", "b", "c"),
        default_seconds=3000,
        overrides={
            ("hotel", "a"): 600,
            ("a", "b"): 600,
            ("b", "c"): 600,
            ("c", "hotel"): 600,
        },
    )

    first = optimize_day_route(request(stops=stops, travel_arcs=travel_arcs))
    second = optimize_day_route(
        request(stops=tuple(reversed(stops)), travel_arcs=tuple(reversed(travel_arcs)))
    )

    assert first == second
    assert first.status is OptimizationStatus.OPTIMIZED
    assert first.ordered_item_ids == ("alpha", "bravo", "charlie")
    assert first.total_travel_seconds == 2400
    assert first.issues == ()


def test_locked_anchor_and_appointment_window_are_never_broken() -> None:
    museum = RouteStop(
        item_id="museum",
        location_id="museum-location",
        duration_seconds=3600,
        constraint=StopConstraint.APPOINTMENT,
        appointment_window=TimeWindow(start_at=at(10), end_at=at(11)),
    )
    lunch = RouteStop(
        item_id="lunch",
        location_id="lunch-location",
        duration_seconds=3600,
        constraint=StopConstraint.LOCKED,
        fixed_start_at=at(12),
    )
    garden = flexible("garden", "garden-location", duration_seconds=2400)
    travel_arcs = complete_arcs(
        ("hotel", "museum-location", "garden-location", "lunch-location"),
        default_seconds=600,
    )

    result = optimize_day_route(request(stops=(garden, lunch, museum), travel_arcs=travel_arcs))

    assert result.status is OptimizationStatus.OPTIMIZED
    assert result.ordered_item_ids == ("garden", "museum", "lunch")
    scheduled = {stop.item_id: stop for stop in result.scheduled_stops}
    assert scheduled["museum"].starts_at == at(10)
    assert scheduled["museum"].ends_at == at(11)
    assert scheduled["lunch"].starts_at == at(12)
    assert scheduled["lunch"].ends_at == at(13)
    assert result.total_wait_seconds == 3000


def test_local_swap_search_improves_directed_cheapest_insertion_route() -> None:
    values = {
        ("hotel", "a"): 22,
        ("hotel", "b"): 19,
        ("hotel", "c"): 17,
        ("hotel", "d"): 7,
        ("a", "hotel"): 18,
        ("a", "b"): 22,
        ("a", "c"): 14,
        ("a", "d"): 10,
        ("b", "hotel"): 9,
        ("b", "a"): 17,
        ("b", "c"): 25,
        ("b", "d"): 8,
        ("c", "hotel"): 27,
        ("c", "a"): 14,
        ("c", "b"): 26,
        ("c", "d"): 16,
        ("d", "hotel"): 17,
        ("d", "a"): 5,
        ("d", "b"): 25,
        ("d", "c"): 10,
    }
    travel_arcs = tuple(
        arc(origin, destination, seconds) for (origin, destination), seconds in values.items()
    )
    stops = tuple(
        flexible(location, location, duration_seconds=60) for location in ("a", "b", "c", "d")
    )

    result = optimize_day_route(request(stops=stops, travel_arcs=travel_arcs))

    # Cheapest insertion first produces d-c-a-b (62 seconds). The bounded
    # neighborhood search deterministically swaps a/c and reduces it to 61.
    assert result.ordered_item_ids == ("d", "a", "c", "b")
    assert result.total_travel_seconds == 61


def test_equal_cost_ties_use_item_ids_not_caller_order() -> None:
    stops = (
        flexible("zulu", "z"),
        flexible("alpha", "a"),
        flexible("mike", "m"),
    )
    travel_arcs = complete_arcs(("hotel", "a", "m", "z"), default_seconds=60)

    result = optimize_day_route(request(stops=stops, travel_arcs=travel_arcs))

    assert result.ordered_item_ids == ("alpha", "mike", "zulu")


def test_locked_start_that_cannot_be_reached_is_structured_infeasible() -> None:
    locked = RouteStop(
        item_id="reserved-entry",
        location_id="venue",
        duration_seconds=1800,
        constraint=StopConstraint.LOCKED,
        fixed_start_at=at(9, 30),
    )

    result = optimize_day_route(
        request(
            stops=(locked,),
            travel_arcs=(arc("hotel", "venue", 3600), arc("venue", "hotel", 600)),
        )
    )

    assert result.status is OptimizationStatus.INFEASIBLE
    assert result.scheduled_stops == ()
    assert result.total_travel_seconds is None
    assert result.issues[0].code is InfeasibilityCode.LOCKED_START_MISSED
    assert result.issues[0].item_id == "reserved-entry"


def test_appointment_visit_must_fully_fit_inside_its_window() -> None:
    appointment = RouteStop(
        item_id="tea",
        location_id="tearoom",
        duration_seconds=1800,
        constraint=StopConstraint.APPOINTMENT,
        appointment_window=TimeWindow(start_at=at(9), end_at=at(9, 30)),
    )

    result = optimize_day_route(
        request(
            stops=(appointment,),
            travel_arcs=(arc("hotel", "tearoom", 60), arc("tearoom", "hotel", 60)),
        )
    )

    assert result.status is OptimizationStatus.INFEASIBLE
    assert result.issues[0].code is InfeasibilityCode.APPOINTMENT_WINDOW_MISSED
    assert result.issues[0].item_id == "tea"


def test_missing_reverse_arc_is_not_inferred_from_known_direction() -> None:
    result = optimize_day_route(
        request(
            stops=(flexible("viewpoint", "hill"),),
            travel_arcs=(arc("hotel", "hill", 600),),
        )
    )

    assert result.status is OptimizationStatus.INFEASIBLE
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.code is InfeasibilityCode.MISSING_TRAVEL_ARC
    assert issue.item_id is None
    assert issue.origin_location_id == "hill"
    assert issue.destination_location_id == "hotel"


def test_later_stop_can_bridge_a_missing_partial_return_arc() -> None:
    result = optimize_day_route(
        request(
            stops=(flexible("a", "a"), flexible("b", "b")),
            travel_arcs=(
                arc("start", "a", 60),
                arc("a", "b", 60),
                arc("b", "end", 60),
            ),
            start_location_id="start",
            end_location_id="end",
        )
    )

    assert result.status is OptimizationStatus.OPTIMIZED
    assert result.ordered_item_ids == ("a", "b")


def test_later_stop_can_bridge_a_missing_internal_arc() -> None:
    result = optimize_day_route(
        request(
            stops=(
                flexible("a", "a"),
                flexible("b", "b"),
                flexible("c", "c"),
            ),
            travel_arcs=(
                arc("start", "a", 60),
                arc("a", "c", 60),
                arc("c", "b", 60),
                arc("b", "end", 60),
            ),
            start_location_id="start",
            end_location_id="end",
        )
    )

    assert result.status is OptimizationStatus.OPTIMIZED
    assert result.ordered_item_ids == ("a", "c", "b")


def test_final_return_leg_must_fit_before_day_end() -> None:
    result = optimize_day_route(
        request(
            stops=(flexible("gallery", "gallery-location", duration_seconds=1800),),
            travel_arcs=(
                arc("hotel", "gallery-location", 1200),
                arc("gallery-location", "hotel", 1200),
            ),
            day_end_at=at(10),
        )
    )

    assert result.status is OptimizationStatus.INFEASIBLE
    issue = result.issues[0]
    assert issue.code is InfeasibilityCode.DAY_END_EXCEEDED
    assert issue.item_id is None
    assert issue.origin_location_id == "gallery-location"


def test_same_location_visit_requires_no_synthetic_self_arc() -> None:
    result = optimize_day_route(
        request(
            stops=(flexible("hotel-breakfast", "hotel", duration_seconds=1800),),
            travel_arcs=(),
        )
    )

    assert result.status is OptimizationStatus.OPTIMIZED
    assert result.total_travel_seconds == 0
    assert result.scheduled_stops[0].starts_at == at(9)
    assert result.finishes_at == at(9, 30)


def test_absolute_times_are_normalized_to_utc_before_arithmetic() -> None:
    japan = timezone(timedelta(hours=9))
    local_day_start = datetime(2026, 9, 8, 9, tzinfo=japan)
    local_day_end = datetime(2026, 9, 8, 18, tzinfo=japan)
    locked = RouteStop(
        item_id="entry",
        location_id="venue",
        duration_seconds=1800,
        constraint=StopConstraint.LOCKED,
        fixed_start_at=datetime(2026, 9, 8, 10, tzinfo=japan),
    )
    route_request = request(
        stops=(locked,),
        travel_arcs=(arc("hotel", "venue", 600), arc("venue", "hotel", 600)),
        day_start_at=local_day_start,
        day_end_at=local_day_end,
    )

    result = optimize_day_route(route_request)

    assert route_request.day_start_at == at(0)
    assert result.scheduled_stops[0].starts_at == at(1)
    assert result.finishes_at == at(1, 40)


def test_domain_inputs_and_results_are_frozen() -> None:
    stop = flexible("a", "a")
    route_request = request(
        stops=(stop,),
        travel_arcs=(arc("hotel", "a", 60), arc("a", "hotel", 60)),
    )
    result = optimize_day_route(route_request)

    with pytest.raises(FrozenInstanceError):
        stop.item_id = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        route_request.stops = ()  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.issues = ()  # type: ignore[misc]


@pytest.mark.parametrize(
    "stop",
    [
        RouteStop(item_id="valid", location_id="place", duration_seconds=60),
    ],
)
def test_request_rejects_duplicate_stop_ids(stop: RouteStop) -> None:
    with pytest.raises(ValueError, match="stop item IDs must be unique"):
        request(stops=(stop, stop), travel_arcs=())


def test_request_rejects_more_than_the_small_day_limit() -> None:
    stops = tuple(flexible(f"item-{index}", "hotel") for index in range(MAX_STOPS_PER_DAY + 1))

    with pytest.raises(ValueError, match="cannot contain more"):
        request(stops=stops, travel_arcs=())


def test_request_rejects_duplicate_or_unknown_arc_pairs() -> None:
    stop = flexible("a", "a")
    duplicate = arc("hotel", "a", 60)

    with pytest.raises(ValueError, match="arc pairs must be unique"):
        request(stops=(stop,), travel_arcs=(duplicate, duplicate))
    with pytest.raises(ValueError, match="only request locations"):
        request(stops=(stop,), travel_arcs=(arc("hotel", "unknown", 60),))


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        (
            {"appointment_window": TimeWindow(start_at=at(10), end_at=at(11))},
            "flexible stops",
        ),
        (
            {"constraint": StopConstraint.APPOINTMENT},
            "appointment stops require",
        ),
        (
            {"constraint": StopConstraint.LOCKED},
            "locked stops require",
        ),
    ],
)
def test_stop_constraint_shapes_are_strict(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        RouteStop(item_id="item", location_id="place", duration_seconds=60, **kwargs)  # type: ignore[arg-type]


def test_times_must_be_aware_whole_seconds_and_ordered() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        TimeWindow(
            start_at=datetime(2026, 9, 8, 10),
            end_at=datetime(2026, 9, 8, 11),
        )
    with pytest.raises(ValueError, match="whole-second"):
        TimeWindow(start_at=at(10).replace(microsecond=1), end_at=at(11))
    with pytest.raises(ValueError, match="must be after"):
        TimeWindow(start_at=at(11), end_at=at(10))
    new_york = ZoneInfo("America/New_York")
    with pytest.raises(ValueError, match="real timezone wall time"):
        TimeWindow(
            start_at=datetime(2024, 3, 10, 2, 30, tzinfo=new_york),
            end_at=datetime(2024, 3, 10, 4, tzinfo=new_york),
        )


def test_duration_and_self_arc_values_are_strict() -> None:
    with pytest.raises(ValueError, match="between 1"):
        flexible("item", "place", duration_seconds=0)
    with pytest.raises(ValueError, match="non-negative integer"):
        arc("a", "b", -1)
    with pytest.raises(ValueError, match="same-location"):
        arc("a", "a", 1)
    with pytest.raises(ValueError, match="cannot exceed"):
        arc("a", "b", MAX_TRAVEL_DURATION_SECONDS + 1)


def test_datetime_overflow_returns_structured_day_end_failure() -> None:
    route_request = request(
        stops=(flexible("edge", "edge", duration_seconds=1),),
        travel_arcs=(arc("start", "edge", 60), arc("edge", "end", 0)),
        start_location_id="start",
        end_location_id="end",
        day_start_at=datetime(9999, 12, 31, 23, 59, 30, tzinfo=timezone.utc),
        day_end_at=datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
    )

    result = optimize_day_route(route_request)

    assert result.status is OptimizationStatus.INFEASIBLE
    assert result.issues[0].code is InfeasibilityCode.DAY_END_EXCEEDED
