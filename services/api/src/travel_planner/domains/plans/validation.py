"""Deterministic validation for itinerary time and opening-hour constraints."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
from itertools import pairwise
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_ZERO_DURATION = timedelta(0)
_UTC = timezone.utc


class ScheduleIssueSeverity(str, Enum):
    """Whether an issue prevents a schedule from being published."""

    ERROR = "error"
    WARNING = "warning"


class ScheduleIssueCode(str, Enum):
    """Stable, provider-neutral classifications emitted by the validator."""

    INVALID_TRIP_DATE_RANGE = "invalid_trip_date_range"
    INVALID_TIMEZONE = "invalid_timezone"
    INVALID_TIMESTAMP = "invalid_timestamp"
    INVALID_INTERVAL = "invalid_interval"
    OUTSIDE_TRIP_DATE_RANGE = "outside_trip_date_range"
    LOCAL_DATE_MISMATCH = "local_date_mismatch"
    CROSSES_LOCAL_DAY = "crosses_local_day"
    DUPLICATE_ITEM_ID = "duplicate_item_id"
    ITEM_OVERLAP = "item_overlap"
    INVALID_BUFFER = "invalid_buffer"
    DUPLICATE_TRAVEL_LEG = "duplicate_travel_leg"
    INVALID_TRAVEL_DURATION = "invalid_travel_duration"
    TRAVEL_TIME_UNKNOWN = "travel_time_unknown"
    INSUFFICIENT_TRANSITION_TIME = "insufficient_transition_time"
    OPENING_HOURS_UNKNOWN = "opening_hours_unknown"
    OPENING_HOURS_STALE = "opening_hours_stale"
    OPENING_HOURS_INVALID = "opening_hours_invalid"
    PLACE_CLOSED = "place_closed"
    OUTSIDE_OPENING_HOURS = "outside_opening_hours"


class OpeningHoursRequirement(str, Enum):
    """Whether an item represents a place whose hours must be checked."""

    NOT_APPLICABLE = "not_applicable"
    REQUIRED = "required"


@dataclass(frozen=True, slots=True)
class WeeklyOpeningPeriod:
    """One recurring local-wall-time opening period using Monday as day zero."""

    opens_weekday: int
    opens_at: time
    closes_weekday: int
    closes_at: time


@dataclass(frozen=True, slots=True)
class PlaceOpeningHours:
    """Opening-hour facts and their freshness boundary for one place.

    ``periods=None`` means the facts are unknown. An empty tuple means the place is
    explicitly known to have no opening period.
    """

    timezone: str
    periods: tuple[WeeklyOpeningPeriod, ...] | None
    expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class ScheduledItem:
    """One planned activity expressed as absolute, timezone-aware timestamps."""

    item_id: str
    local_date: date
    starts_at: datetime
    ends_at: datetime
    buffer_before: timedelta = _ZERO_DURATION
    buffer_after: timedelta = _ZERO_DURATION
    opening_hours_requirement: OpeningHoursRequirement = OpeningHoursRequirement.NOT_APPLICABLE
    opening_hours: PlaceOpeningHours | None = None


@dataclass(frozen=True, slots=True)
class TravelLeg:
    """A directed travel estimate between two scheduled activities.

    ``duration=None`` means that no usable estimate was available. This is a
    recognizable degradation rather than an assumed zero-length journey.
    """

    from_item_id: str
    to_item_id: str
    duration: timedelta | None


@dataclass(frozen=True, slots=True)
class ScheduleValidationRequest:
    """Complete deterministic input for one trip schedule validation run."""

    trip_start_date: date
    trip_end_date: date
    trip_timezone: str
    evaluated_at: datetime
    items: tuple[ScheduledItem, ...]
    travel_legs: tuple[TravelLeg, ...] = ()


@dataclass(frozen=True, slots=True)
class ScheduleIssue:
    """One structured schedule error or warning."""

    code: ScheduleIssueCode
    severity: ScheduleIssueSeverity
    item_ids: tuple[str, ...] = ()
    local_date: date | None = None
    timezone: str | None = None
    required_gap: timedelta | None = None
    available_gap: timedelta | None = None


@dataclass(frozen=True, slots=True)
class ScheduleValidationResult:
    """Stable validation output suitable for a later publication gate."""

    issues: tuple[ScheduleIssue, ...]

    @property
    def is_valid(self) -> bool:
        """Return whether the schedule contains no blocking error."""
        return all(issue.severity is not ScheduleIssueSeverity.ERROR for issue in self.issues)

    @property
    def errors(self) -> tuple[ScheduleIssue, ...]:
        """Return only publication-blocking issues."""
        return tuple(
            issue for issue in self.issues if issue.severity is ScheduleIssueSeverity.ERROR
        )

    @property
    def warnings(self) -> tuple[ScheduleIssue, ...]:
        """Return only recognizable degraded-data conditions."""
        return tuple(
            issue for issue in self.issues if issue.severity is ScheduleIssueSeverity.WARNING
        )


@dataclass(frozen=True, slots=True)
class _ValidatedItem:
    item: ScheduledItem
    starts_utc: datetime
    ends_utc: datetime


_ISSUE_ORDER = {code: index for index, code in enumerate(ScheduleIssueCode)}


def validate_schedule(request: ScheduleValidationRequest) -> ScheduleValidationResult:
    """Validate one itinerary without I/O, framework state, or supplier-specific types."""
    issues: list[ScheduleIssue] = []
    if request.trip_end_date < request.trip_start_date:
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.INVALID_TRIP_DATE_RANGE,
                severity=ScheduleIssueSeverity.ERROR,
            )
        )

    trip_zone = _load_zone(request.trip_timezone)
    if trip_zone is None:
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.INVALID_TIMEZONE,
                severity=ScheduleIssueSeverity.ERROR,
                timezone=request.trip_timezone,
            )
        )

    evaluated_utc = _as_valid_utc(request.evaluated_at)
    if evaluated_utc is None:
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.INVALID_TIMESTAMP,
                severity=ScheduleIssueSeverity.ERROR,
            )
        )

    _validate_unique_item_ids(request.items, issues)
    valid_items = _validate_items(request, trip_zone, issues)
    ordered_items = tuple(
        sorted(
            valid_items,
            key=lambda value: (value.starts_utc, value.ends_utc, value.item.item_id),
        )
    )

    _validate_overlaps(ordered_items, issues)
    _validate_opening_hours(ordered_items, evaluated_utc, issues)
    travel_by_pair = _index_travel_legs(request.travel_legs, issues)
    _validate_transitions(ordered_items, travel_by_pair, issues)

    return ScheduleValidationResult(issues=tuple(sorted(issues, key=_issue_sort_key)))


def _load_zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        return None


def _as_valid_utc(value: datetime) -> datetime | None:
    """Normalize an aware real wall time, rejecting naive and DST-gap values."""
    try:
        if value.tzinfo is None or value.utcoffset() is None:
            return None
        normalized = value.astimezone(_UTC)
        round_trip = normalized.astimezone(value.tzinfo)
    except (OverflowError, ValueError):
        return None
    if round_trip.replace(tzinfo=None) != value.replace(tzinfo=None):
        return None
    return normalized


def _validate_unique_item_ids(
    items: tuple[ScheduledItem, ...], issues: list[ScheduleIssue]
) -> None:
    counts: dict[str, int] = {}
    for item in items:
        counts[item.item_id] = counts.get(item.item_id, 0) + 1
    for item_id, count in sorted(counts.items()):
        if count > 1:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.DUPLICATE_ITEM_ID,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=(item_id,),
                )
            )


def _validate_items(
    request: ScheduleValidationRequest,
    trip_zone: ZoneInfo | None,
    issues: list[ScheduleIssue],
) -> tuple[_ValidatedItem, ...]:
    valid_items: list[_ValidatedItem] = []
    for item in request.items:
        if item.buffer_before < _ZERO_DURATION or item.buffer_after < _ZERO_DURATION:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.INVALID_BUFFER,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=(item.item_id,),
                    local_date=item.local_date,
                )
            )

        starts_utc = _as_valid_utc(item.starts_at)
        ends_utc = _as_valid_utc(item.ends_at)
        if starts_utc is None or ends_utc is None:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.INVALID_TIMESTAMP,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=(item.item_id,),
                    local_date=item.local_date,
                )
            )
            continue
        if ends_utc <= starts_utc:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.INVALID_INTERVAL,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=(item.item_id,),
                    local_date=item.local_date,
                )
            )
            continue

        valid_item = _ValidatedItem(item=item, starts_utc=starts_utc, ends_utc=ends_utc)
        valid_items.append(valid_item)
        if not request.trip_start_date <= item.local_date <= request.trip_end_date:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.OUTSIDE_TRIP_DATE_RANGE,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=(item.item_id,),
                    local_date=item.local_date,
                )
            )
        if trip_zone is not None:
            _validate_item_local_date(valid_item, trip_zone, issues)

    return tuple(valid_items)


def _validate_item_local_date(
    valid_item: _ValidatedItem,
    trip_zone: ZoneInfo,
    issues: list[ScheduleIssue],
) -> None:
    item = valid_item.item
    starts_local = _safe_astimezone(valid_item.starts_utc, trip_zone)
    ends_local = _safe_astimezone(valid_item.ends_utc, trip_zone)
    if starts_local is None or ends_local is None:
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.INVALID_TIMESTAMP,
                severity=ScheduleIssueSeverity.ERROR,
                item_ids=(item.item_id,),
                local_date=item.local_date,
                timezone=trip_zone.key,
            )
        )
        return
    if starts_local.date() != item.local_date:
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.LOCAL_DATE_MISMATCH,
                severity=ScheduleIssueSeverity.ERROR,
                item_ids=(item.item_id,),
                local_date=item.local_date,
                timezone=trip_zone.key,
            )
        )
    if starts_local.date() != ends_local.date():
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.CROSSES_LOCAL_DAY,
                severity=ScheduleIssueSeverity.ERROR,
                item_ids=(item.item_id,),
                local_date=item.local_date,
                timezone=trip_zone.key,
            )
        )


def _validate_overlaps(items: tuple[_ValidatedItem, ...], issues: list[ScheduleIssue]) -> None:
    for index, left in enumerate(items):
        for right in items[index + 1 :]:
            if right.starts_utc >= left.ends_utc:
                break
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.ITEM_OVERLAP,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=(left.item.item_id, right.item.item_id),
                    local_date=left.item.local_date,
                    available_gap=right.starts_utc - left.ends_utc,
                )
            )


def _validate_opening_hours(
    items: tuple[_ValidatedItem, ...],
    evaluated_utc: datetime | None,
    issues: list[ScheduleIssue],
) -> None:
    for valid_item in items:
        facts = valid_item.item.opening_hours
        if facts is None:
            if valid_item.item.opening_hours_requirement is OpeningHoursRequirement.REQUIRED:
                issues.append(
                    ScheduleIssue(
                        code=ScheduleIssueCode.OPENING_HOURS_UNKNOWN,
                        severity=ScheduleIssueSeverity.WARNING,
                        item_ids=(valid_item.item.item_id,),
                        local_date=valid_item.item.local_date,
                    )
                )
            continue
        item_ids = (valid_item.item.item_id,)
        place_zone = _load_zone(facts.timezone)
        if place_zone is None:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.INVALID_TIMEZONE,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=item_ids,
                    local_date=valid_item.item.local_date,
                    timezone=facts.timezone,
                )
            )
            continue
        if facts.periods is None:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.OPENING_HOURS_UNKNOWN,
                    severity=ScheduleIssueSeverity.WARNING,
                    item_ids=item_ids,
                    local_date=valid_item.item.local_date,
                    timezone=facts.timezone,
                )
            )
            continue

        expires_utc = _as_valid_utc(facts.expires_at) if facts.expires_at is not None else None
        if evaluated_utc is None or expires_utc is None or evaluated_utc >= expires_utc:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.OPENING_HOURS_STALE,
                    severity=ScheduleIssueSeverity.WARNING,
                    item_ids=item_ids,
                    local_date=valid_item.item.local_date,
                    timezone=facts.timezone,
                )
            )
            continue

        if not facts.periods:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.PLACE_CLOSED,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=item_ids,
                    local_date=valid_item.item.local_date,
                    timezone=facts.timezone,
                )
            )
            continue

        intervals = _concrete_open_intervals(facts.periods, valid_item, place_zone)
        if intervals is None:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.OPENING_HOURS_INVALID,
                    severity=ScheduleIssueSeverity.WARNING,
                    item_ids=item_ids,
                    local_date=valid_item.item.local_date,
                    timezone=facts.timezone,
                )
            )
            continue
        if not any(
            opens_utc <= valid_item.starts_utc and valid_item.ends_utc <= closes_utc
            for opens_utc, closes_utc in intervals
        ):
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.OUTSIDE_OPENING_HOURS,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=item_ids,
                    local_date=valid_item.item.local_date,
                    timezone=facts.timezone,
                )
            )


def _concrete_open_intervals(
    periods: tuple[WeeklyOpeningPeriod, ...],
    item: _ValidatedItem,
    zone: ZoneInfo,
) -> tuple[tuple[datetime, datetime], ...] | None:
    starts_local = _safe_astimezone(item.starts_utc, zone)
    ends_local = _safe_astimezone(item.ends_utc, zone)
    if starts_local is None or ends_local is None:
        return None
    item_start_date = starts_local.date()
    item_end_date = ends_local.date()
    week_start = _safe_date_add(item_start_date, -item_start_date.weekday())
    if week_start is None:
        return None
    intervals: list[tuple[datetime, datetime]] = []
    for period in periods:
        day_span = _opening_day_span(period)
        if day_span is None:
            return None
        for week_offset in (-1, 0, 1):
            opens_date = _safe_date_add(
                week_start,
                (week_offset * 7) + period.opens_weekday,
            )
            if opens_date is None:
                continue
            closes_date = _safe_date_add(opens_date, day_span)
            if closes_date is None:
                continue
            if closes_date < item_start_date or opens_date > item_end_date:
                continue
            opens_utc = _resolve_wall_boundary(opens_date, period.opens_at, zone, earliest=True)
            closes_utc = _resolve_wall_boundary(closes_date, period.closes_at, zone, earliest=False)
            if opens_utc is None or closes_utc is None or closes_utc <= opens_utc:
                return None
            intervals.append((opens_utc, closes_utc))
    return _merge_intervals(intervals)


def _safe_date_add(value: date, days: int) -> date | None:
    try:
        return value + timedelta(days=days)
    except OverflowError:
        return None


def _safe_astimezone(value: datetime, zone: ZoneInfo) -> datetime | None:
    try:
        return value.astimezone(zone)
    except (OverflowError, ValueError):
        return None


def _opening_day_span(period: WeeklyOpeningPeriod) -> int | None:
    if (
        not 0 <= period.opens_weekday <= 6
        or not 0 <= period.closes_weekday <= 6
        or period.opens_at.tzinfo is not None
        or period.closes_at.tzinfo is not None
    ):
        return None
    day_span = (period.closes_weekday - period.opens_weekday) % 7
    if day_span == 0 and period.closes_at <= period.opens_at:
        return None
    return day_span


def _resolve_wall_boundary(
    local_date: date,
    local_time: time,
    zone: ZoneInfo,
    *,
    earliest: bool,
) -> datetime | None:
    wall_time = datetime.combine(local_date, local_time)
    candidates: set[datetime] = set()
    for fold in (0, 1):
        try:
            candidate = wall_time.replace(tzinfo=zone, fold=fold)
            candidate_utc = candidate.astimezone(_UTC)
            if candidate_utc.astimezone(zone).replace(tzinfo=None) == wall_time:
                candidates.add(candidate_utc)
        except (OverflowError, ValueError):
            continue
    if not candidates:
        return None
    return min(candidates) if earliest else max(candidates)


def _merge_intervals(
    intervals: list[tuple[datetime, datetime]],
) -> tuple[tuple[datetime, datetime], ...]:
    merged: list[tuple[datetime, datetime]] = []
    for starts_at, ends_at in sorted(intervals):
        if not merged or starts_at > merged[-1][1]:
            merged.append((starts_at, ends_at))
            continue
        previous_start, previous_end = merged[-1]
        merged[-1] = (previous_start, max(previous_end, ends_at))
    return tuple(merged)


def _index_travel_legs(
    legs: tuple[TravelLeg, ...], issues: list[ScheduleIssue]
) -> dict[tuple[str, str], timedelta | None]:
    indexed: dict[tuple[str, str], timedelta | None] = {}
    duplicate_pairs: set[tuple[str, str]] = set()
    for leg in legs:
        pair = (leg.from_item_id, leg.to_item_id)
        if pair in indexed:
            duplicate_pairs.add(pair)
            indexed[pair] = _merge_duplicate_travel_durations(indexed[pair], leg.duration)
        else:
            indexed[pair] = leg.duration
        if leg.duration is not None and leg.duration < _ZERO_DURATION:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.INVALID_TRAVEL_DURATION,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=pair,
                )
            )
    for pair in sorted(duplicate_pairs):
        issues.append(
            ScheduleIssue(
                code=ScheduleIssueCode.DUPLICATE_TRAVEL_LEG,
                severity=ScheduleIssueSeverity.ERROR,
                item_ids=pair,
            )
        )
    return indexed


def _merge_duplicate_travel_durations(
    left: timedelta | None, right: timedelta | None
) -> timedelta | None:
    if left is None or right is None:
        return None
    return max(left, right)


def _validate_transitions(
    items: tuple[_ValidatedItem, ...],
    travel_by_pair: dict[tuple[str, str], timedelta | None],
    issues: list[ScheduleIssue],
) -> None:
    for left, right in pairwise(items):
        if left.item.local_date != right.item.local_date:
            continue
        pair = (left.item.item_id, right.item.item_id)
        travel_duration = travel_by_pair.get(pair)
        if travel_duration is None:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.TRAVEL_TIME_UNKNOWN,
                    severity=ScheduleIssueSeverity.WARNING,
                    item_ids=pair,
                    local_date=right.item.local_date,
                )
            )
            travel_duration = _ZERO_DURATION
        elif travel_duration < _ZERO_DURATION:
            continue

        before = max(left.item.buffer_after, _ZERO_DURATION)
        after = max(right.item.buffer_before, _ZERO_DURATION)
        try:
            required_gap = before + travel_duration + after
        except OverflowError:
            required_gap = timedelta.max
        available_gap = right.starts_utc - left.ends_utc
        if available_gap < required_gap:
            issues.append(
                ScheduleIssue(
                    code=ScheduleIssueCode.INSUFFICIENT_TRANSITION_TIME,
                    severity=ScheduleIssueSeverity.ERROR,
                    item_ids=pair,
                    local_date=right.item.local_date,
                    required_gap=required_gap,
                    available_gap=available_gap,
                )
            )


def _issue_sort_key(issue: ScheduleIssue) -> tuple[date, tuple[str, ...], int, str, str]:
    return (
        issue.local_date or date.min,
        issue.item_ids,
        _ISSUE_ORDER[issue.code],
        issue.timezone or "",
        issue.severity.value,
    )
