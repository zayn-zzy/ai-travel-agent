"""Tests for deterministic itinerary time and opening-hour validation."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from travel_planner.domains.plans.validation import (
    OpeningHoursRequirement,
    PlaceOpeningHours,
    ScheduledItem,
    ScheduleIssueCode,
    ScheduleIssueSeverity,
    ScheduleValidationRequest,
    TravelLeg,
    WeeklyOpeningPeriod,
    validate_schedule,
)

TOKYO = ZoneInfo("Asia/Tokyo")
NEW_YORK = ZoneInfo("America/New_York")
UTC = timezone.utc
TRIP_DATE = date(2026, 10, 12)  # Monday
EVALUATED_AT = datetime(2026, 10, 1, tzinfo=UTC)
FRESH_UNTIL = datetime(2026, 10, 20, tzinfo=UTC)


def _at(
    local_date: date,
    hour: int,
    minute: int = 0,
    *,
    zone: ZoneInfo = TOKYO,
    fold: int = 0,
) -> datetime:
    return datetime(
        local_date.year,
        local_date.month,
        local_date.day,
        hour,
        minute,
        tzinfo=zone,
        fold=fold,
    )


def _item(
    item_id: str,
    starts_at: datetime,
    ends_at: datetime,
    *,
    local_date: date | None = None,
    before_minutes: int = 0,
    after_minutes: int = 0,
    opening_hours_requirement: OpeningHoursRequirement = (OpeningHoursRequirement.NOT_APPLICABLE),
    opening_hours: PlaceOpeningHours | None = None,
) -> ScheduledItem:
    return ScheduledItem(
        item_id=item_id,
        local_date=local_date or starts_at.date(),
        starts_at=starts_at,
        ends_at=ends_at,
        buffer_before=timedelta(minutes=before_minutes),
        buffer_after=timedelta(minutes=after_minutes),
        opening_hours_requirement=opening_hours_requirement,
        opening_hours=opening_hours,
    )


def _request(
    *items: ScheduledItem,
    legs: tuple[TravelLeg, ...] = (),
    trip_start: date = TRIP_DATE,
    trip_end: date = TRIP_DATE,
    timezone: str = "Asia/Tokyo",
    evaluated_at: datetime = EVALUATED_AT,
) -> ScheduleValidationRequest:
    return ScheduleValidationRequest(
        trip_start_date=trip_start,
        trip_end_date=trip_end,
        trip_timezone=timezone,
        evaluated_at=evaluated_at,
        items=items,
        travel_legs=legs,
    )


def _hours(
    *periods: WeeklyOpeningPeriod,
    timezone: str = "Asia/Tokyo",
    expires_at: datetime | None = FRESH_UNTIL,
) -> PlaceOpeningHours:
    return PlaceOpeningHours(
        timezone=timezone,
        periods=periods,
        expires_at=expires_at,
    )


def _codes(request: ScheduleValidationRequest) -> tuple[ScheduleIssueCode, ...]:
    return tuple(issue.code for issue in validate_schedule(request).issues)


def _mutate_frozen(value: object, attribute: str, replacement: object) -> None:
    setattr(value, attribute, replacement)


def test_valid_schedule_accepts_exact_opening_and_transition_boundaries() -> None:
    opening_hours = _hours(
        WeeklyOpeningPeriod(0, time(9), 0, time(18)),
    )
    first = _item(
        "temple",
        _at(TRIP_DATE, 9),
        _at(TRIP_DATE, 10),
        after_minutes=10,
        opening_hours=opening_hours,
    )
    second = _item(
        "museum",
        _at(TRIP_DATE, 10, 30),
        _at(TRIP_DATE, 18),
        before_minutes=5,
        opening_hours=opening_hours,
    )

    result = validate_schedule(
        _request(first, second, legs=(TravelLeg("temple", "museum", timedelta(minutes=15)),))
    )

    assert result.is_valid
    assert result.issues == ()
    assert result.errors == ()
    assert result.warnings == ()


def test_domain_inputs_and_results_are_frozen() -> None:
    item = _item("frozen", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10))
    result = validate_schedule(_request(item))

    with pytest.raises(FrozenInstanceError):
        _mutate_frozen(item, "item_id", "changed")
    with pytest.raises(FrozenInstanceError):
        _mutate_frozen(result, "issues", ())


def test_overlap_detection_uses_exclusive_end_boundary() -> None:
    first = _item("first", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10))
    touching = _item("touching", _at(TRIP_DATE, 10), _at(TRIP_DATE, 11))
    overlapping = _item("overlapping", _at(TRIP_DATE, 10, 30), _at(TRIP_DATE, 11, 30))

    assert ScheduleIssueCode.ITEM_OVERLAP not in _codes(
        _request(first, touching, legs=(TravelLeg("first", "touching", timedelta(0)),))
    )
    assert ScheduleIssueCode.ITEM_OVERLAP in _codes(
        _request(
            touching,
            overlapping,
            legs=(TravelLeg("touching", "overlapping", timedelta(0)),),
        )
    )


def test_transition_combines_travel_and_both_activity_buffers() -> None:
    first = _item("first", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10), after_minutes=5)
    second = _item("second", _at(TRIP_DATE, 10, 25), _at(TRIP_DATE, 11), before_minutes=5)

    result = validate_schedule(
        _request(first, second, legs=(TravelLeg("first", "second", timedelta(minutes=20)),))
    )

    issue = next(
        issue
        for issue in result.errors
        if issue.code is ScheduleIssueCode.INSUFFICIENT_TRANSITION_TIME
    )
    assert issue.required_gap == timedelta(minutes=30)
    assert issue.available_gap == timedelta(minutes=25)


def test_missing_travel_is_a_warning_but_known_buffers_still_apply() -> None:
    first = _item("first", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10), after_minutes=10)
    second = _item("second", _at(TRIP_DATE, 10, 10), _at(TRIP_DATE, 11), before_minutes=5)

    result = validate_schedule(_request(first, second))

    assert {issue.code for issue in result.issues} == {
        ScheduleIssueCode.TRAVEL_TIME_UNKNOWN,
        ScheduleIssueCode.INSUFFICIENT_TRANSITION_TIME,
    }
    assert not result.is_valid
    assert result.warnings[0].severity is ScheduleIssueSeverity.WARNING


def test_required_place_without_opening_facts_is_explicitly_unknown() -> None:
    item = _item(
        "place",
        _at(TRIP_DATE, 9),
        _at(TRIP_DATE, 10),
        opening_hours_requirement=OpeningHoursRequirement.REQUIRED,
    )

    result = validate_schedule(_request(item))

    assert result.is_valid
    assert _codes(_request(item)) == (ScheduleIssueCode.OPENING_HOURS_UNKNOWN,)


def test_invalid_buffers_and_travel_durations_are_blocking() -> None:
    first = _item("first", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10), after_minutes=-1)
    second = _item("second", _at(TRIP_DATE, 11), _at(TRIP_DATE, 12))

    assert {
        ScheduleIssueCode.INVALID_BUFFER,
        ScheduleIssueCode.INVALID_TRAVEL_DURATION,
    }.issubset(
        set(
            _codes(
                _request(
                    first,
                    second,
                    legs=(TravelLeg("first", "second", timedelta(minutes=-1)),),
                )
            )
        )
    )


def test_extreme_transition_components_saturate_instead_of_overflowing() -> None:
    first = ScheduledItem(
        item_id="first",
        local_date=TRIP_DATE,
        starts_at=_at(TRIP_DATE, 9),
        ends_at=_at(TRIP_DATE, 10),
        buffer_after=timedelta.max,
    )
    second = ScheduledItem(
        item_id="second",
        local_date=TRIP_DATE,
        starts_at=_at(TRIP_DATE, 11),
        ends_at=_at(TRIP_DATE, 12),
        buffer_before=timedelta.max,
    )

    result = validate_schedule(
        _request(first, second, legs=(TravelLeg("first", "second", timedelta.max),))
    )

    issue = next(
        issue
        for issue in result.errors
        if issue.code is ScheduleIssueCode.INSUFFICIENT_TRANSITION_TIME
    )
    assert issue.required_gap == timedelta.max


def test_travel_is_not_required_across_itinerary_days() -> None:
    next_date = TRIP_DATE + timedelta(days=1)
    first = _item("first", _at(TRIP_DATE, 20), _at(TRIP_DATE, 21))
    second = _item("second", _at(next_date, 9), _at(next_date, 10))

    assert validate_schedule(_request(first, second, trip_end=next_date)).issues == ()


def test_cross_day_and_trip_date_boundary_violations_are_distinct() -> None:
    next_date = TRIP_DATE + timedelta(days=1)
    crossing = _item(
        "crossing",
        _at(TRIP_DATE, 23, 30),
        _at(next_date, 0, 30),
    )
    outside = _item("outside", _at(next_date, 9), _at(next_date, 10))

    crossing_codes = _codes(_request(crossing))
    outside_codes = _codes(_request(outside))

    assert ScheduleIssueCode.CROSSES_LOCAL_DAY in crossing_codes
    assert ScheduleIssueCode.OUTSIDE_TRIP_DATE_RANGE in outside_codes


def test_declared_local_date_must_match_trip_timezone_conversion() -> None:
    next_date = TRIP_DATE + timedelta(days=1)
    item = _item(
        "mismatch",
        _at(next_date, 9),
        _at(next_date, 10),
        local_date=TRIP_DATE,
    )

    assert _codes(_request(item)) == (ScheduleIssueCode.LOCAL_DATE_MISMATCH,)


def test_invalid_trip_and_iana_timezones_are_reported() -> None:
    item = _item("item", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10))
    bad_hours = PlaceOpeningHours(
        timezone="Mars/Olympus_Mons",
        periods=None,
        expires_at=None,
    )
    bad_place = _item(
        "bad-place",
        _at(TRIP_DATE, 11),
        _at(TRIP_DATE, 12),
        opening_hours=bad_hours,
    )

    result = validate_schedule(
        _request(
            item,
            bad_place,
            timezone="not/a-zone",
            trip_start=TRIP_DATE + timedelta(days=1),
            legs=(TravelLeg("item", "bad-place", timedelta(0)),),
        )
    )

    assert ScheduleIssueCode.INVALID_TRIP_DATE_RANGE in _codes(
        _request(item, trip_start=TRIP_DATE + timedelta(days=1))
    )
    invalid_zones = [
        issue.timezone
        for issue in result.errors
        if issue.code is ScheduleIssueCode.INVALID_TIMEZONE
    ]
    assert invalid_zones == ["not/a-zone", "Mars/Olympus_Mons"]


def test_naive_and_nonexistent_dst_gap_timestamps_are_rejected() -> None:
    spring_date = date(2024, 3, 10)
    naive = _item(
        "naive",
        datetime(2024, 3, 10, 1),
        datetime(2024, 3, 10, 2),
        local_date=spring_date,
    )
    nonexistent = _item(
        "gap",
        _at(spring_date, 2, 15, zone=NEW_YORK),
        _at(spring_date, 3, 30, zone=NEW_YORK),
    )

    for item in (naive, nonexistent):
        assert _codes(
            _request(
                item,
                trip_start=spring_date,
                trip_end=spring_date,
                timezone="America/New_York",
                evaluated_at=datetime(2024, 3, 1, tzinfo=UTC),
            )
        ) == (ScheduleIssueCode.INVALID_TIMESTAMP,)


def test_dst_spring_forward_transition_uses_elapsed_utc_time() -> None:
    spring_date = date(2024, 3, 10)
    first = _item(
        "first",
        _at(spring_date, 1, zone=NEW_YORK),
        _at(spring_date, 1, 30, zone=NEW_YORK),
    )
    second = _item(
        "second",
        _at(spring_date, 3, zone=NEW_YORK),
        _at(spring_date, 3, 30, zone=NEW_YORK),
        before_minutes=5,
    )
    first = ScheduledItem(
        item_id=first.item_id,
        local_date=first.local_date,
        starts_at=first.starts_at,
        ends_at=first.ends_at,
        buffer_after=timedelta(minutes=5),
    )

    result = validate_schedule(
        _request(
            first,
            second,
            legs=(TravelLeg("first", "second", timedelta(minutes=20)),),
            trip_start=spring_date,
            trip_end=spring_date,
            timezone="America/New_York",
            evaluated_at=datetime(2024, 3, 1, tzinfo=UTC),
        )
    )

    assert result.issues == ()


def test_dst_fall_back_fold_is_ordered_by_instant_not_wall_clock() -> None:
    fall_date = date(2024, 11, 3)
    first = _item(
        "first",
        _at(fall_date, 0, 30, zone=NEW_YORK),
        _at(fall_date, 1, 45, zone=NEW_YORK, fold=0),
    )
    second = _item(
        "second",
        _at(fall_date, 1, 30, zone=NEW_YORK, fold=1),
        _at(fall_date, 2, zone=NEW_YORK),
    )

    result = validate_schedule(
        _request(
            first,
            second,
            legs=(TravelLeg("first", "second", timedelta(0)),),
            trip_start=fall_date,
            trip_end=fall_date,
            timezone="America/New_York",
            evaluated_at=datetime(2024, 11, 1, tzinfo=UTC),
        )
    )

    assert result.issues == ()


def test_dst_fold_can_represent_a_positive_interval_with_equal_wall_times() -> None:
    fall_date = date(2024, 11, 3)
    item = _item(
        "fold",
        _at(fall_date, 1, 30, zone=NEW_YORK, fold=0),
        _at(fall_date, 1, 30, zone=NEW_YORK, fold=1),
    )

    assert (
        validate_schedule(
            _request(
                item,
                trip_start=fall_date,
                trip_end=fall_date,
                timezone="America/New_York",
                evaluated_at=datetime(2024, 11, 1, tzinfo=UTC),
            )
        ).issues
        == ()
    )


def test_opening_hours_distinguish_unknown_closed_and_stale() -> None:
    item_args = (_at(TRIP_DATE, 10), _at(TRIP_DATE, 11))
    unknown = _item(
        "unknown",
        *item_args,
        opening_hours=PlaceOpeningHours("Asia/Tokyo", None, None),
    )
    closed = _item("closed", *item_args, opening_hours=_hours())
    stale = _item(
        "stale",
        *item_args,
        opening_hours=_hours(expires_at=datetime(2026, 9, 30, tzinfo=UTC)),
    )

    unknown_result = validate_schedule(_request(unknown))
    closed_result = validate_schedule(_request(closed))
    stale_result = validate_schedule(_request(stale))

    assert _codes(_request(unknown)) == (ScheduleIssueCode.OPENING_HOURS_UNKNOWN,)
    assert unknown_result.is_valid
    assert _codes(_request(closed)) == (ScheduleIssueCode.PLACE_CLOSED,)
    assert not closed_result.is_valid
    assert _codes(_request(stale)) == (ScheduleIssueCode.OPENING_HOURS_STALE,)
    assert stale_result.is_valid


def test_adjacent_opening_periods_merge_and_outside_time_is_rejected() -> None:
    opening_hours = _hours(
        WeeklyOpeningPeriod(0, time(9), 0, time(12)),
        WeeklyOpeningPeriod(0, time(12), 0, time(17)),
    )
    spanning = _item(
        "spanning",
        _at(TRIP_DATE, 11, 30),
        _at(TRIP_DATE, 12, 30),
        opening_hours=opening_hours,
    )
    too_early = _item(
        "early",
        _at(TRIP_DATE, 8, 59),
        _at(TRIP_DATE, 9, 30),
        opening_hours=opening_hours,
    )

    assert validate_schedule(_request(spanning)).issues == ()
    assert _codes(_request(too_early)) == (ScheduleIssueCode.OUTSIDE_OPENING_HOURS,)


def test_overnight_and_sunday_week_wrap_opening_periods_are_supported() -> None:
    saturday = date(2026, 10, 17)
    monday = date(2026, 10, 19)
    overnight = _item(
        "overnight",
        _at(saturday, 1),
        _at(saturday, 1, 30),
        opening_hours=_hours(WeeklyOpeningPeriod(4, time(22), 5, time(2))),
    )
    week_wrap = _item(
        "week-wrap",
        _at(monday, 0, 30),
        _at(monday, 1),
        opening_hours=_hours(WeeklyOpeningPeriod(6, time(22), 0, time(2))),
    )

    assert (
        validate_schedule(_request(overnight, trip_start=saturday, trip_end=saturday)).issues == ()
    )
    assert validate_schedule(_request(week_wrap, trip_start=monday, trip_end=monday)).issues == ()


def test_opening_hours_cover_both_dst_fold_occurrences() -> None:
    fall_date = date(2024, 11, 3)
    item = _item(
        "late-fold",
        _at(fall_date, 1, 15, zone=NEW_YORK, fold=1),
        _at(fall_date, 1, 45, zone=NEW_YORK, fold=1),
        opening_hours=_hours(
            WeeklyOpeningPeriod(6, time(1), 6, time(2)),
            timezone="America/New_York",
            expires_at=datetime(2024, 11, 4, tzinfo=UTC),
        ),
    )

    assert (
        validate_schedule(
            _request(
                item,
                trip_start=fall_date,
                trip_end=fall_date,
                timezone="America/New_York",
                evaluated_at=datetime(2024, 11, 1, tzinfo=UTC),
            )
        ).issues
        == ()
    )


def test_nonexistent_or_malformed_opening_boundaries_degrade_to_warning() -> None:
    spring_date = date(2024, 3, 10)
    nonexistent = _item(
        "nonexistent",
        _at(spring_date, 3, 30, zone=NEW_YORK),
        _at(spring_date, 4, zone=NEW_YORK),
        opening_hours=_hours(
            WeeklyOpeningPeriod(6, time(2, 15), 6, time(5)),
            timezone="America/New_York",
            expires_at=datetime(2024, 3, 11, tzinfo=UTC),
        ),
    )
    malformed = _item(
        "malformed",
        _at(TRIP_DATE, 10),
        _at(TRIP_DATE, 11),
        opening_hours=_hours(WeeklyOpeningPeriod(0, time(9), 0, time(9))),
    )

    assert _codes(
        _request(
            nonexistent,
            trip_start=spring_date,
            trip_end=spring_date,
            timezone="America/New_York",
            evaluated_at=datetime(2024, 3, 1, tzinfo=UTC),
        )
    ) == (ScheduleIssueCode.OPENING_HOURS_INVALID,)
    assert _codes(_request(malformed)) == (ScheduleIssueCode.OPENING_HOURS_INVALID,)


def test_nonexistent_boundary_in_another_week_does_not_taint_current_hours() -> None:
    prior_sunday = date(2024, 3, 3)
    item = _item(
        "prior-week",
        _at(prior_sunday, 3, 30, zone=NEW_YORK),
        _at(prior_sunday, 4, zone=NEW_YORK),
        opening_hours=_hours(
            WeeklyOpeningPeriod(6, time(2, 15), 6, time(5)),
            timezone="America/New_York",
            expires_at=datetime(2024, 3, 4, tzinfo=UTC),
        ),
    )

    assert (
        validate_schedule(
            _request(
                item,
                trip_start=prior_sunday,
                trip_end=prior_sunday,
                timezone="America/New_York",
                evaluated_at=datetime(2024, 3, 1, tzinfo=UTC),
            )
        ).issues
        == ()
    )


@pytest.mark.parametrize("boundary_date", [date.min, date.max])
def test_opening_week_expansion_is_safe_at_date_boundaries(boundary_date: date) -> None:
    item = ScheduledItem(
        item_id="date-boundary",
        local_date=boundary_date,
        starts_at=datetime.combine(boundary_date, time(12), tzinfo=UTC),
        ends_at=datetime.combine(boundary_date, time(13), tzinfo=UTC),
        opening_hours=PlaceOpeningHours(
            timezone="UTC",
            periods=(
                WeeklyOpeningPeriod(
                    boundary_date.weekday(),
                    time(9),
                    boundary_date.weekday(),
                    time(17),
                ),
            ),
            expires_at=FRESH_UNTIL,
        ),
    )

    result = validate_schedule(
        _request(
            item,
            trip_start=boundary_date,
            trip_end=boundary_date,
            timezone="UTC",
        )
    )

    assert result.issues == ()


@pytest.mark.parametrize(
    ("boundary_date", "zone_name", "start_hour", "open_hour"),
    [
        (date.min, "Asia/Tokyo", 12, 0),
        (date.max, "America/New_York", 9, 8),
    ],
)
def test_opening_wall_time_conversion_degrades_safely_at_datetime_boundaries(
    boundary_date: date,
    zone_name: str,
    start_hour: int,
    open_hour: int,
) -> None:
    zone = ZoneInfo(zone_name)
    item = ScheduledItem(
        item_id="timezone-boundary",
        local_date=boundary_date,
        starts_at=datetime.combine(boundary_date, time(start_hour), tzinfo=zone),
        ends_at=datetime.combine(boundary_date, time(start_hour + 1), tzinfo=zone),
        opening_hours=PlaceOpeningHours(
            timezone=zone_name,
            periods=(
                WeeklyOpeningPeriod(
                    boundary_date.weekday(),
                    time(open_hour),
                    boundary_date.weekday(),
                    time(23),
                ),
            ),
            expires_at=FRESH_UNTIL,
        ),
    )

    result = validate_schedule(
        _request(
            item,
            trip_start=boundary_date,
            trip_end=boundary_date,
            timezone=zone_name,
        )
    )

    assert tuple(issue.code for issue in result.issues) == (
        ScheduleIssueCode.OPENING_HOURS_INVALID,
    )


def test_utc_to_trip_timezone_overflow_is_a_structured_timestamp_error() -> None:
    item = ScheduledItem(
        item_id="trip-zone-overflow",
        local_date=date.max,
        starts_at=datetime.combine(date.max, time(14), tzinfo=UTC),
        ends_at=datetime.combine(date.max, time(15), tzinfo=UTC),
    )

    result = validate_schedule(
        _request(
            item,
            trip_start=date.max,
            trip_end=date.max,
            timezone="Asia/Tokyo",
        )
    )

    assert tuple(issue.code for issue in result.issues) == (ScheduleIssueCode.INVALID_TIMESTAMP,)


def test_utc_to_opening_timezone_overflow_degrades_to_invalid_hours() -> None:
    item = ScheduledItem(
        item_id="place-zone-overflow",
        local_date=date.max,
        starts_at=datetime.combine(date.max, time(14), tzinfo=UTC),
        ends_at=datetime.combine(date.max, time(15), tzinfo=UTC),
        opening_hours=PlaceOpeningHours(
            timezone="Asia/Tokyo",
            periods=(
                WeeklyOpeningPeriod(
                    date.max.weekday(),
                    time(8),
                    date.max.weekday(),
                    time(23),
                ),
            ),
            expires_at=FRESH_UNTIL,
        ),
    )

    result = validate_schedule(
        _request(
            item,
            trip_start=date.max,
            trip_end=date.max,
            timezone="UTC",
        )
    )

    assert tuple(issue.code for issue in result.issues) == (
        ScheduleIssueCode.OPENING_HOURS_INVALID,
    )


def test_issue_order_is_stable_for_permuted_inputs() -> None:
    first = _item("z-first", _at(TRIP_DATE, 9), _at(TRIP_DATE, 10, 30))
    second = _item("a-second", _at(TRIP_DATE, 10), _at(TRIP_DATE, 11))
    legs = (
        TravelLeg("z-first", "a-second", timedelta(minutes=5)),
        TravelLeg("z-first", "a-second", timedelta(minutes=6)),
    )

    forward = validate_schedule(_request(first, second, legs=legs))
    reversed_input = validate_schedule(_request(second, first, legs=tuple(reversed(legs))))

    assert forward == reversed_input
    assert [issue.code for issue in forward.issues] == [
        ScheduleIssueCode.DUPLICATE_TRAVEL_LEG,
        ScheduleIssueCode.ITEM_OVERLAP,
        ScheduleIssueCode.INSUFFICIENT_TRANSITION_TIME,
    ]
