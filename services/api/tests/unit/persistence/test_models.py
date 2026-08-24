"""Unit tests for core travel requirement mappings and constraints."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from travel_planner.persistence import (
    Base,
    ParticipantAgeGroup,
    Trip,
    TripPace,
    TripParticipant,
    TripPreference,
    TripStatus,
    User,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy import Engine


@pytest.fixture
def sqlite_engine() -> Iterator[Engine]:
    """Create a constrained, in-memory database for each model test."""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def make_user(subject: str = "cognito|user-1", *, email: str | None = None) -> User:
    """Build the smallest valid user profile."""
    return User(identity_subject=subject, email=email)


def make_trip(owner: User, **overrides: object) -> Trip:
    """Build a valid two-day trip and apply targeted test overrides."""
    values: dict[str, object] = {
        "owner": owner,
        "title": "Kyoto weekend",
        "destination_text": "Kyoto, Japan",
        "destination_place_id": "places/kyoto",
        "start_date": date(2026, 10, 10),
        "end_date": date(2026, 10, 11),
        "budget_minor": 300_000,
        "currency": "JPY",
        "party_size": 2,
        "timezone": "Asia/Tokyo",
    }
    values.update(overrides)
    return Trip(**values)


def test_complete_requirement_aggregate_uses_portable_domain_types(
    sqlite_engine: Engine,
) -> None:
    """A complete requirement persists UUIDs, integer money, enums, and timestamps."""
    user = make_user()
    trip = make_trip(
        user,
        participants=[
            TripParticipant(
                age_group=ParticipantAgeGroup.ADULT,
                mobility_profile="standard",
                count=2,
            )
        ],
        preferences=[
            TripPreference(
                category="culture",
                value="temples",
                weight=Decimal("0.75"),
                hard_constraint=False,
            )
        ],
    )

    with Session(sqlite_engine, expire_on_commit=False) as session:
        session.add(user)
        session.commit()

        assert isinstance(user.id, UUID)
        assert isinstance(trip.id, UUID)
        assert trip.owner_id == user.id
        assert trip.budget_minor == 300_000
        assert isinstance(trip.budget_minor, int)
        assert trip.status is TripStatus.DRAFT
        assert trip.pace is TripPace.MODERATE
        assert trip.revision == 1
        assert trip.created_at.tzinfo is not None
        assert trip.updated_at.tzinfo is not None
        assert trip.participants[0].age_group is ParticipantAgeGroup.ADULT
        assert trip.preferences[0].weight == Decimal("0.75")


def test_identity_subject_is_immutable_and_nullable_email_is_not_an_identity(
    sqlite_engine: Engine,
) -> None:
    """OIDC subject is stable while distinct profiles may both omit email."""
    first = make_user("issuer-a|stable-subject")
    second = make_user("issuer-a|another-subject")

    with Session(sqlite_engine) as session:
        session.add_all([first, second])
        session.commit()

        with pytest.raises(ValueError, match="identity_subject is immutable"):
            first.identity_subject = "issuer-a|replacement"


@pytest.mark.parametrize("duplicate_field", ["identity_subject", "email"])
def test_user_identity_fields_are_unique_when_present(
    sqlite_engine: Engine,
    duplicate_field: str,
) -> None:
    """Neither an OIDC subject nor a populated email can identify two users."""
    first = make_user("subject-1", email="traveler@example.com")
    second = make_user("subject-2", email="other@example.com")
    if duplicate_field == "identity_subject":
        second = make_user("subject-1", email="other@example.com")
    else:
        second.email = "traveler@example.com"

    with Session(sqlite_engine) as session:
        session.add_all([first, second])
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize(
    ("overrides", "constraint_name"),
    [
        ({"budget_minor": -1}, "budget"),
        ({"currency": "jpy"}, "currency"),
        ({"currency": "JP1"}, "currency"),
        ({"party_size": 0}, "party"),
        ({"party_size": 21}, "party"),
        (
            {"start_date": date(2026, 10, 11), "end_date": date(2026, 10, 10)},
            "date order",
        ),
        (
            {"start_date": date(2026, 1, 1), "end_date": date(2026, 2, 1)},
            "date span",
        ),
        ({"destination_place_id": " "}, "place ID"),
        ({"special_requirements": "x" * 2001}, "special requirements"),
        ({"revision": 0}, "revision"),
    ],
)
def test_trip_rejects_invalid_money_dates_and_mvp_limits(
    sqlite_engine: Engine,
    overrides: dict[str, object],
    constraint_name: str,
) -> None:
    """Database checks reject invalid trip requirements regardless of API callers."""
    trip = make_trip(make_user(), **overrides)

    with Session(sqlite_engine) as session:
        session.add(trip)
        with pytest.raises(IntegrityError, match="CHECK constraint failed"):
            session.commit()

    assert constraint_name


def test_status_pace_participant_and_preference_constraints_are_strict(
    sqlite_engine: Engine,
) -> None:
    """Only reviewed enum values and bounded participant/preference values persist."""
    owner = make_user()
    trip = make_trip(owner)

    with Session(sqlite_engine) as session:
        session.add(trip)
        session.flush()
        with pytest.raises(IntegrityError, match="CHECK constraint failed"):
            session.execute(
                text("UPDATE trips SET status = 'unknown' WHERE id = :trip_id"),
                {"trip_id": trip.id.hex},
            )

    invalid_participant = TripParticipant(
        trip=make_trip(make_user("participant-owner")),
        age_group=ParticipantAgeGroup.ADULT,
        mobility_profile="standard",
        count=0,
    )
    with Session(sqlite_engine) as session:
        session.add(invalid_participant)
        with pytest.raises(IntegrityError, match="CHECK constraint failed"):
            session.commit()

    invalid_preference = TripPreference(
        trip=make_trip(make_user("preference-owner")),
        category="culture",
        value="temples",
        weight=Decimal("1.01"),
    )
    with Session(sqlite_engine) as session:
        session.add(invalid_preference)
        with pytest.raises(IntegrityError, match="CHECK constraint failed"):
            session.commit()


@pytest.mark.parametrize("child_type", ["participant", "preference"])
def test_trip_child_groups_are_unique(
    sqlite_engine: Engine,
    child_type: str,
) -> None:
    """A trip cannot contain duplicate aggregate rows for the same requirement."""
    trip = make_trip(make_user())
    if child_type == "participant":
        trip.participants = [
            TripParticipant(
                age_group=ParticipantAgeGroup.ADULT,
                mobility_profile="standard",
                count=1,
            ),
            TripParticipant(
                age_group=ParticipantAgeGroup.ADULT,
                mobility_profile="standard",
                count=1,
            ),
        ]
    else:
        trip.preferences = [
            TripPreference(category="pace", value="slow"),
            TripPreference(category="pace", value="slow"),
        ]

    with Session(sqlite_engine) as session:
        session.add(trip)
        with pytest.raises(IntegrityError):
            session.commit()


def test_database_cascades_user_and_trip_children(sqlite_engine: Engine) -> None:
    """Physical aggregate deletion cannot leave orphan requirement rows."""
    trip = make_trip(
        make_user(),
        participants=[
            TripParticipant(
                age_group=ParticipantAgeGroup.ADULT,
                mobility_profile="standard",
                count=2,
            )
        ],
        preferences=[TripPreference(category="culture", value="temples")],
    )

    with Session(sqlite_engine) as session:
        session.add(trip)
        session.commit()
        session.delete(trip.owner)
        session.commit()

        assert session.scalar(select(func.count()).select_from(User)) == 0
        assert session.scalar(select(func.count()).select_from(Trip)) == 0
        assert session.scalar(select(func.count()).select_from(TripParticipant)) == 0
        assert session.scalar(select(func.count()).select_from(TripPreference)) == 0
