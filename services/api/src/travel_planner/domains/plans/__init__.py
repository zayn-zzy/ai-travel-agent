"""Provider-neutral itinerary validation domain boundary."""

from travel_planner.domains.plans.validation import (
    OpeningHoursRequirement,
    PlaceOpeningHours,
    ScheduledItem,
    ScheduleIssue,
    ScheduleIssueCode,
    ScheduleIssueSeverity,
    ScheduleValidationRequest,
    ScheduleValidationResult,
    TravelLeg,
    WeeklyOpeningPeriod,
    validate_schedule,
)

__all__ = [
    "OpeningHoursRequirement",
    "PlaceOpeningHours",
    "ScheduleIssue",
    "ScheduleIssueCode",
    "ScheduleIssueSeverity",
    "ScheduleValidationRequest",
    "ScheduleValidationResult",
    "ScheduledItem",
    "TravelLeg",
    "WeeklyOpeningPeriod",
    "validate_schedule",
]
