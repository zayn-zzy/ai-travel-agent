"""Deterministic use cases for creating and editing trip requirements."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, TypeVar

from travel_planner.api.schemas.trips import (
    MoneyInput,
    ParticipantResponse,
    PreferenceResponse,
    TripCreate,
    TripPage,
    TripResponse,
    TripUpdate,
)
from travel_planner.domains.trips.errors import (
    TripArchivedError,
    TripCursorError,
    TripDateRangeError,
    TripLockedError,
    TripNotFoundError,
    TripRevisionConflictError,
)
from travel_planner.domains.trips.repository import (
    add_trip,
    get_owned_trip,
    list_owned_trips,
)
from travel_planner.persistence.models import (
    MAX_TRIP_DAYS,
    Trip,
    TripParticipant,
    TripPreference,
    TripStatus,
    User,
)

if TYPE_CHECKING:
    from datetime import date
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


async def create_trip(
    session: AsyncSession,
    *,
    owner: User,
    payload: TripCreate,
) -> TripResponse:
    """Create a complete draft aggregate in the caller's transaction."""
    trip = Trip(
        owner_id=owner.id,
        title=payload.title if payload.title is not None else _default_title(payload.destination),
        destination_text=payload.destination,
        destination_place_id=payload.destination_place_id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        budget_minor=payload.budget.amount_minor,
        currency=payload.budget.currency,
        party_size=sum(participant.count for participant in payload.party),
        pace=payload.pace,
        timezone=payload.timezone,
        special_requirements=payload.special_requirements,
        participants=[
            TripParticipant(
                age_group=participant.age_group,
                mobility_profile=participant.mobility_profile,
                count=participant.count,
            )
            for participant in payload.party
        ],
        preferences=[
            TripPreference(
                category=preference.category,
                value=preference.value,
                weight=Decimal(str(preference.weight)),
                hard_constraint=preference.hard_constraint,
            )
            for preference in payload.preferences
        ],
    )
    return trip_to_response(await add_trip(session, trip))


async def get_trip(
    session: AsyncSession,
    *,
    owner: User,
    trip_id: UUID,
) -> TripResponse:
    """Return an owner-visible trip or the ownership-obscuring 404."""
    trip = await get_owned_trip(session, trip_id=trip_id, owner_id=owner.id)
    if trip is None:
        raise TripNotFoundError
    return trip_to_response(trip)


async def get_trip_page(
    session: AsyncSession,
    *,
    owner: User,
    cursor: UUID | None,
    limit: int,
    include_archived: bool,
) -> TripPage:
    """List only trips owned by the authenticated application user."""
    page = await list_owned_trips(
        session,
        owner_id=owner.id,
        cursor=cursor,
        limit=limit,
        include_archived=include_archived,
    )
    if page is None:
        raise TripCursorError
    trips, next_cursor = page
    return TripPage(
        items=[trip_to_response(trip) for trip in trips],
        next_cursor=next_cursor,
    )


async def update_trip(
    session: AsyncSession,
    *,
    owner: User,
    trip_id: UUID,
    payload: TripUpdate,
) -> TripResponse:
    """Patch an owned draft under a row lock and increment its revision."""
    trip = await get_owned_trip(
        session,
        trip_id=trip_id,
        owner_id=owner.id,
        for_update=True,
    )
    if trip is None:
        raise TripNotFoundError
    if trip.status == TripStatus.ARCHIVED:
        raise TripArchivedError
    if trip.status == TripStatus.READY:
        raise TripLockedError
    if trip.revision != payload.revision:
        raise TripRevisionConflictError

    fields = payload.model_fields_set
    if "title" in fields:
        trip.title = _required(payload.title)
    if "destination" in fields:
        trip.destination_text = _required(payload.destination)
    if "destination_place_id" in fields:
        trip.destination_place_id = payload.destination_place_id
    if "budget" in fields:
        budget = _required(payload.budget)
        trip.budget_minor = budget.amount_minor
        trip.currency = budget.currency
    if "pace" in fields:
        trip.pace = _required(payload.pace)
    if "timezone" in fields:
        trip.timezone = _required(payload.timezone)
    if "special_requirements" in fields:
        trip.special_requirements = payload.special_requirements

    new_start_date = _required(payload.start_date) if "start_date" in fields else trip.start_date
    new_end_date = _required(payload.end_date) if "end_date" in fields else trip.end_date
    _ensure_date_range(new_start_date, new_end_date)
    trip.start_date = new_start_date
    trip.end_date = new_end_date

    replacement_participants: list[TripParticipant] | None = None
    replacement_preferences: list[TripPreference] | None = None
    if "party" in fields:
        party = _required(payload.party)
        replacement_participants = [
            TripParticipant(
                age_group=participant.age_group,
                mobility_profile=participant.mobility_profile,
                count=participant.count,
            )
            for participant in party
        ]
        trip.party_size = sum(participant.count for participant in party)
    if "preferences" in fields:
        preferences = _required(payload.preferences)
        replacement_preferences = [
            TripPreference(
                category=preference.category,
                value=preference.value,
                weight=Decimal(str(preference.weight)),
                hard_constraint=preference.hard_constraint,
            )
            for preference in preferences
        ]

    # Delete the previous child rows before inserting replacements.  A single
    # flush after assigning both collections can otherwise insert a row with a
    # still-occupied aggregate-unique key (for example, the same adult group).
    if replacement_participants is not None:
        trip.participants.clear()
    if replacement_preferences is not None:
        trip.preferences.clear()
    if replacement_participants is not None or replacement_preferences is not None:
        await session.flush()
    if replacement_participants is not None:
        trip.participants = replacement_participants
    if replacement_preferences is not None:
        trip.preferences = replacement_preferences

    trip.revision += 1
    await session.flush()
    return trip_to_response(trip)


async def archive_trip(
    session: AsyncSession,
    *,
    owner: User,
    trip_id: UUID,
) -> None:
    """Idempotently archive one owned trip while concealing other owners."""
    trip = await get_owned_trip(
        session,
        trip_id=trip_id,
        owner_id=owner.id,
        for_update=True,
    )
    if trip is None:
        raise TripNotFoundError
    if trip.status != TripStatus.ARCHIVED:
        trip.status = TripStatus.ARCHIVED
        trip.revision += 1
        await session.flush()


def trip_to_response(trip: Trip) -> TripResponse:
    """Map ORM state into the only public Trip representation."""
    participants = sorted(
        trip.participants,
        key=lambda participant: (
            participant.age_group.value,
            participant.mobility_profile.casefold(),
            str(participant.id),
        ),
    )
    preferences = sorted(
        trip.preferences,
        key=lambda preference: (
            preference.category.casefold(),
            preference.value.casefold(),
            str(preference.id),
        ),
    )
    return TripResponse(
        id=trip.id,
        title=trip.title,
        destination=trip.destination_text,
        destination_place_id=trip.destination_place_id,
        start_date=trip.start_date,
        end_date=trip.end_date,
        budget=MoneyInput(amount_minor=trip.budget_minor, currency=trip.currency),
        party_size=trip.party_size,
        party=[
            ParticipantResponse(
                id=participant.id,
                age_group=participant.age_group,
                mobility_profile=participant.mobility_profile,
                count=participant.count,
            )
            for participant in participants
        ],
        preferences=[
            PreferenceResponse(
                id=preference.id,
                category=preference.category,
                value=preference.value,
                weight=float(preference.weight),
                hard_constraint=preference.hard_constraint,
            )
            for preference in preferences
        ],
        pace=trip.pace,
        timezone=trip.timezone,
        special_requirements=trip.special_requirements,
        status=trip.status,
        revision=trip.revision,
        created_at=trip.created_at,
        updated_at=trip.updated_at,
    )


def _ensure_date_range(start_date: date, end_date: date) -> None:
    if end_date < start_date or (end_date - start_date).days >= MAX_TRIP_DAYS:
        raise TripDateRangeError


def _default_title(destination: str) -> str:
    suffix = "之旅"
    return f"{destination[: 200 - len(suffix)]}{suffix}"


def _required(value: T | None) -> T:
    if value is None:  # protected by TripUpdate validation
        raise RuntimeError("required patch value is missing")
    return value
