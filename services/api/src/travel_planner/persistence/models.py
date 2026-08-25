"""SQLAlchemy mappings for users and structured travel requirements."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum as PythonEnum
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    false,
    func,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import (
    NO_VALUE,
    AttributeEventToken,
    LoaderCallableStatus,
    Mapped,
    mapped_column,
    relationship,
)
from sqlalchemy.sql.elements import ColumnElement

from travel_planner.persistence.base import Base

if TYPE_CHECKING:
    from sqlalchemy.sql.compiler import SQLCompiler

    from travel_planner.persistence.planning_models import Plan

MAX_TRIP_DAYS = 31
MAX_PARTY_SIZE = 20


class _TripDateSpanIsWithinLimit(ColumnElement[bool]):
    """Dialect-aware expression for the inclusive MVP trip duration."""

    inherit_cache = True
    type = Boolean()


@compiles(_TripDateSpanIsWithinLimit, "sqlite")
def _compile_sqlite_trip_date_span(
    _: _TripDateSpanIsWithinLimit,
    __: SQLCompiler,
    **___: object,
) -> str:
    return f"julianday(end_date) - julianday(start_date) <= {MAX_TRIP_DAYS - 1}"


@compiles(_TripDateSpanIsWithinLimit, "postgresql")
def _compile_postgresql_trip_date_span(
    _: _TripDateSpanIsWithinLimit,
    __: SQLCompiler,
    **___: object,
) -> str:
    return f"end_date - start_date <= {MAX_TRIP_DAYS - 1}"


def _utc_now() -> datetime:
    """Return an aware UTC timestamp for ORM-managed writes."""
    return datetime.now(timezone.utc)


def _currency_constraint(column_name: str, *, name: str) -> CheckConstraint:
    """Require a portable three-uppercase-letter ISO 4217 code shape."""
    letters = " AND ".join(
        f"substr({column_name}, {position}, 1) BETWEEN 'A' AND 'Z'" for position in range(1, 4)
    )
    return CheckConstraint(
        f"length({column_name}) = 3 AND {letters}",
        name=name,
    )


class UUIDPrimaryKeyMixin:
    """Provide application-generated UUID primary keys on every entity."""

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)


class TimestampMixin:
    """Provide creation and last-modification timestamps."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        onupdate=_utc_now,
        server_default=func.now(),
        nullable=False,
    )


class TripStatus(str, PythonEnum):
    """Lifecycle states for an editable travel requirement."""

    DRAFT = "draft"
    READY = "ready"
    ARCHIVED = "archived"


class TripPace(str, PythonEnum):
    """Requested itinerary intensity."""

    SLOW = "slow"
    MODERATE = "moderate"
    ACTIVE = "active"


class ParticipantAgeGroup(str, PythonEnum):
    """Privacy-preserving age bands used for itinerary constraints."""

    INFANT = "infant"
    CHILD = "child"
    ADULT = "adult"
    SENIOR = "senior"


TRIP_STATUS_TYPE = Enum(
    TripStatus,
    name="trip_status",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)

TRIP_PACE_TYPE = Enum(
    TripPace,
    name="trip_pace",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)

PARTICIPANT_AGE_GROUP_TYPE = Enum(
    ParticipantAgeGroup,
    name="participant_age_group",
    native_enum=False,
    create_constraint=False,
    validate_strings=True,
    values_callable=lambda members: [member.value for member in members],
)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Application profile linked to one immutable identity-provider subject."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("identity_subject", name="uq_users_identity_subject"),
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint(
            "length(identity_subject) BETWEEN 1 AND 255",
            name="identity_subject_length",
        ),
        CheckConstraint(
            "display_name IS NULL OR length(trim(display_name)) BETWEEN 1 AND 100",
            name="display_name_length",
        ),
        CheckConstraint("length(locale) BETWEEN 2 AND 35", name="locale_length"),
        _currency_constraint("home_currency", name="home_currency_format"),
    )

    identity_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    locale: Mapped[str] = mapped_column(String(35), default="zh-CN", server_default="zh-CN")
    home_currency: Mapped[str] = mapped_column(String(3), default="JPY", server_default="JPY")

    trips: Mapped[list[Trip]] = relationship(
        back_populates="owner",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Trip(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Aggregate root for a user's structured travel requirements."""

    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("length(trim(title)) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint(
            "length(trim(destination_text)) BETWEEN 1 AND 500",
            name="destination_text_length",
        ),
        CheckConstraint(
            "destination_place_id IS NULL OR length(trim(destination_place_id)) BETWEEN 1 AND 255",
            name="destination_place_id_length",
        ),
        CheckConstraint("start_date <= end_date", name="date_order"),
        CheckConstraint(
            _TripDateSpanIsWithinLimit(),
            name="date_span",
        ),
        CheckConstraint("budget_minor >= 0", name="budget_nonnegative"),
        _currency_constraint("currency", name="currency_format"),
        CheckConstraint(
            f"party_size BETWEEN 1 AND {MAX_PARTY_SIZE}",
            name="party_size_range",
        ),
        CheckConstraint(
            "status IN ('draft', 'ready', 'archived')",
            name="trip_status",
        ),
        CheckConstraint(
            "pace IN ('slow', 'moderate', 'active')",
            name="trip_pace",
        ),
        CheckConstraint("length(trim(timezone)) BETWEEN 1 AND 64", name="timezone_length"),
        CheckConstraint(
            "special_requirements IS NULL OR length(trim(special_requirements)) BETWEEN 1 AND 2000",
            name="special_requirements_length",
        ),
        CheckConstraint("revision >= 1", name="revision_positive"),
        Index("ix_trips_owner_id", "owner_id"),
    )

    owner_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", name="fk_trips_owner_id_users", ondelete="CASCADE"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    destination_text: Mapped[str] = mapped_column(String(500), nullable=False)
    destination_place_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    budget_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    party_size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[TripStatus] = mapped_column(
        TRIP_STATUS_TYPE,
        default=TripStatus.DRAFT,
        server_default=TripStatus.DRAFT.value,
        nullable=False,
    )
    pace: Mapped[TripPace] = mapped_column(
        TRIP_PACE_TYPE,
        default=TripPace.MODERATE,
        server_default=TripPace.MODERATE.value,
        nullable=False,
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    special_requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)

    owner: Mapped[User] = relationship(back_populates="trips")
    participants: Mapped[list[TripParticipant]] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    preferences: Mapped[list[TripPreference]] = relationship(
        back_populates="trip",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    plans: Mapped[list[Plan]] = relationship(
        "Plan",
        back_populates="trip",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class TripParticipant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An anonymous participant group with shared accessibility needs."""

    __tablename__ = "trip_participants"
    __table_args__ = (
        UniqueConstraint(
            "trip_id",
            "age_group",
            "mobility_profile",
            name="uq_trip_participants_group",
        ),
        CheckConstraint(
            "length(trim(mobility_profile)) BETWEEN 1 AND 100",
            name="mobility_profile_length",
        ),
        CheckConstraint(
            f"count BETWEEN 1 AND {MAX_PARTY_SIZE}",
            name="count_range",
        ),
        CheckConstraint(
            "age_group IN ('infant', 'child', 'adult', 'senior')",
            name="participant_age_group",
        ),
        Index("ix_trip_participants_trip_id", "trip_id"),
    )

    trip_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("trips.id", name="fk_trip_participants_trip_id_trips", ondelete="CASCADE"),
        nullable=False,
    )
    age_group: Mapped[ParticipantAgeGroup] = mapped_column(
        PARTICIPANT_AGE_GROUP_TYPE,
        nullable=False,
    )
    mobility_profile: Mapped[str] = mapped_column(
        String(100),
        default="standard",
        server_default="standard",
        nullable=False,
    )
    count: Mapped[int] = mapped_column(Integer, nullable=False)

    trip: Mapped[Trip] = relationship(back_populates="participants")


class TripPreference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A weighted hard or soft preference attached to one trip."""

    __tablename__ = "trip_preferences"
    __table_args__ = (
        UniqueConstraint(
            "trip_id",
            "category",
            "value",
            name="uq_trip_preferences_category_value",
        ),
        CheckConstraint(
            "length(trim(category)) BETWEEN 1 AND 50",
            name="category_length",
        ),
        CheckConstraint("length(trim(value)) BETWEEN 1 AND 255", name="value_length"),
        CheckConstraint("weight BETWEEN 0 AND 1", name="weight_range"),
        Index("ix_trip_preferences_trip_id", "trip_id"),
    )

    trip_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("trips.id", name="fk_trip_preferences_trip_id_trips", ondelete="CASCADE"),
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    weight: Mapped[Decimal] = mapped_column(
        Numeric(3, 2),
        default=Decimal("1.00"),
        server_default="1.00",
        nullable=False,
    )
    hard_constraint: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )

    trip: Mapped[Trip] = relationship(back_populates="preferences")


@event.listens_for(User.identity_subject, "set", retval=True, active_history=True)
def _keep_identity_subject_immutable(
    _: User,
    value: str,
    old_value: str | LoaderCallableStatus,
    __: AttributeEventToken,
) -> str:
    """Reject reassignment even when the persisted attribute was expired."""
    if old_value is not NO_VALUE and old_value != value:
        raise ValueError("identity_subject is immutable")
    return value
