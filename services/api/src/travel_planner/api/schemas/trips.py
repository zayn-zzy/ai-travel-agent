"""Public request and response schemas for travel requirements."""

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003 - Pydantic resolves these at runtime
from decimal import Decimal, DecimalException
from typing import Annotated
from uuid import UUID  # noqa: TC003 - Pydantic resolves this at runtime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from travel_planner.persistence.models import (
    MAX_PARTY_SIZE,
    MAX_TRIP_DAYS,
    ParticipantAgeGroup,
    TripPace,
    TripStatus,
)

MAX_BUDGET_MINOR = 10_000_000_000_000
MAX_PARTICIPANT_GROUPS = 20
MAX_PREFERENCES = 30


class TripSchema(BaseModel):
    """Reject unknown public fields and trim bounded user-entered strings."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MoneyInput(TripSchema):
    """An exact amount expressed in the currency's minimum unit."""

    amount_minor: Annotated[int, Field(strict=True, ge=0, le=MAX_BUDGET_MINOR)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class ParticipantInput(TripSchema):
    """A privacy-preserving group of travelers with the same needs."""

    age_group: ParticipantAgeGroup
    mobility_profile: Annotated[str, Field(min_length=1, max_length=100)] = "standard"
    count: Annotated[int, Field(strict=True, ge=1, le=MAX_PARTY_SIZE)]


class PreferenceInput(TripSchema):
    """A hard constraint or weighted soft travel preference."""

    category: Annotated[str, Field(min_length=1, max_length=50)]
    value: Annotated[str, Field(min_length=1, max_length=255)]
    weight: Annotated[float, Field(strict=True, ge=0, le=1, multiple_of=0.01)] = 1.0
    hard_constraint: bool = False

    @field_validator("weight", mode="before")
    @classmethod
    def validate_persistable_weight_precision(cls, value: object) -> object:
        """Reject floats whose public value cannot survive NUMERIC(3,2)."""
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            return value
        try:
            exact_value = Decimal(str(value))
            if not exact_value.is_finite() or exact_value != exact_value.quantize(Decimal("0.01")):
                raise ValueError("weight cannot have more than two decimal places")
        except DecimalException:
            raise ValueError("weight must be a finite decimal") from None
        return value


class TripRequirements(TripSchema):
    """Fields shared by create requests and complete requirement replacement."""

    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    destination: Annotated[str, Field(min_length=1, max_length=500)]
    destination_place_id: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    start_date: date
    end_date: date
    budget: MoneyInput
    party: Annotated[
        list[ParticipantInput],
        Field(min_length=1, max_length=MAX_PARTICIPANT_GROUPS),
    ]
    preferences: Annotated[list[PreferenceInput], Field(max_length=MAX_PREFERENCES)] = []
    pace: TripPace = TripPace.MODERATE
    timezone: Annotated[str, Field(min_length=1, max_length=64)] = "Asia/Tokyo"
    special_requirements: Annotated[str, Field(min_length=1, max_length=2000)] | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        """Require a real IANA time-zone identifier."""
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA identifier") from None
        return value

    @model_validator(mode="after")
    def validate_structured_constraints(self) -> TripRequirements:
        """Apply deterministic date, party, and uniqueness constraints."""
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days >= MAX_TRIP_DAYS:
            raise ValueError(f"trip duration cannot exceed {MAX_TRIP_DAYS} days")

        party_size = sum(participant.count for participant in self.party)
        if party_size > MAX_PARTY_SIZE:
            raise ValueError(f"party size cannot exceed {MAX_PARTY_SIZE}")
        participant_groups = {
            (participant.age_group, participant.mobility_profile.casefold())
            for participant in self.party
        }
        if len(participant_groups) != len(self.party):
            raise ValueError("participant groups must be unique")

        preferences = {
            (preference.category.casefold(), preference.value.casefold())
            for preference in self.preferences
        }
        if len(preferences) != len(self.preferences):
            raise ValueError("preferences must be unique")
        return self


class TripCreate(TripRequirements):
    """Create one structured trip requirement aggregate."""


class TripUpdate(TripSchema):
    """Patch editable trip fields with optimistic revision checking."""

    revision: Annotated[int, Field(strict=True, ge=1)]
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    destination: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    destination_place_id: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    start_date: date | None = None
    end_date: date | None = None
    budget: MoneyInput | None = None
    party: (
        Annotated[
            list[ParticipantInput],
            Field(min_length=1, max_length=MAX_PARTICIPANT_GROUPS),
        ]
        | None
    ) = None
    preferences: Annotated[list[PreferenceInput], Field(max_length=MAX_PREFERENCES)] | None = None
    pace: TripPace | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    special_requirements: Annotated[str, Field(min_length=1, max_length=2000)] | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        """Validate a supplied time zone while allowing an omitted patch field."""
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("timezone must be a valid IANA identifier") from None
        return value

    @model_validator(mode="after")
    def validate_patch(self) -> TripUpdate:
        """Reject empty updates and validate complete nested replacements."""
        changed_fields = self.model_fields_set - {"revision"}
        if not changed_fields:
            raise ValueError("at least one editable field is required")
        nullable_fields = {"destination_place_id", "special_requirements"}
        for field_name in changed_fields - nullable_fields:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")

        if self.start_date is not None and self.end_date is not None:
            _validate_date_range(self.start_date, self.end_date)
        if self.party is not None:
            _validate_party(self.party)
        if self.preferences is not None:
            _validate_preferences(self.preferences)
        return self


class ParticipantResponse(ParticipantInput):
    """Persisted participant group."""

    id: UUID


class PreferenceResponse(PreferenceInput):
    """Persisted preference or hard constraint."""

    id: UUID


class TripResponse(TripSchema):
    """Complete owner-visible travel requirement."""

    id: UUID
    title: str
    destination: str
    destination_place_id: str | None
    start_date: date
    end_date: date
    budget: MoneyInput
    party_size: int
    party: list[ParticipantResponse]
    preferences: list[PreferenceResponse]
    pace: TripPace
    timezone: str
    special_requirements: str | None
    status: TripStatus
    revision: int
    created_at: datetime
    updated_at: datetime


class TripPage(TripSchema):
    """Cursor-paginated trips owned by the authenticated user."""

    items: list[TripResponse]
    next_cursor: UUID | None = None


def _validate_date_range(start_date: date, end_date: date) -> None:
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    if (end_date - start_date).days >= MAX_TRIP_DAYS:
        raise ValueError(f"trip duration cannot exceed {MAX_TRIP_DAYS} days")


def _validate_party(party: list[ParticipantInput]) -> None:
    if sum(participant.count for participant in party) > MAX_PARTY_SIZE:
        raise ValueError(f"party size cannot exceed {MAX_PARTY_SIZE}")
    groups = {
        (participant.age_group, participant.mobility_profile.casefold()) for participant in party
    }
    if len(groups) != len(party):
        raise ValueError("participant groups must be unique")


def _validate_preferences(preferences: list[PreferenceInput]) -> None:
    values = {
        (preference.category.casefold(), preference.value.casefold()) for preference in preferences
    }
    if len(values) != len(preferences):
        raise ValueError("preferences must be unique")
