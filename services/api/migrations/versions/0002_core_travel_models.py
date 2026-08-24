"""Add users and structured travel requirements.

Revision ID: 0002_core_travel_models
Revises: 0001_database_foundation
Create Date: 2026-08-24
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.elements import ColumnElement

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.sql.compiler import SQLCompiler

revision: str = "0002_core_travel_models"
down_revision: str | None = "0001_database_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MAX_TRIP_DAYS = 31
MAX_PARTY_SIZE = 20


class _MigrationTripDateSpanIsWithinLimit(ColumnElement[bool]):
    """Render the historical duration constraint for each supported dialect."""

    inherit_cache = True
    type = sa.Boolean()


@compiles(_MigrationTripDateSpanIsWithinLimit, "sqlite")
def _compile_sqlite_trip_date_span(
    _: _MigrationTripDateSpanIsWithinLimit,
    __: SQLCompiler,
    **___: object,
) -> str:
    return f"julianday(end_date) - julianday(start_date) <= {MAX_TRIP_DAYS - 1}"


@compiles(_MigrationTripDateSpanIsWithinLimit, "postgresql")
def _compile_postgresql_trip_date_span(
    _: _MigrationTripDateSpanIsWithinLimit,
    __: SQLCompiler,
    **___: object,
) -> str:
    return f"end_date - start_date <= {MAX_TRIP_DAYS - 1}"


def _currency_constraint(column_name: str, *, name: str) -> sa.CheckConstraint:
    """Build the portable uppercase three-letter currency check."""
    letters = " AND ".join(
        f"substr({column_name}, {position}, 1) BETWEEN 'A' AND 'Z'" for position in range(1, 4)
    )
    return sa.CheckConstraint(
        f"length({column_name}) = 3 AND {letters}",
        name=op.f(name),
    )


def upgrade() -> None:
    """Create user profiles and the trip-requirement aggregate."""
    op.create_table(
        "users",
        sa.Column("identity_subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("display_name", sa.String(length=100), nullable=True),
        sa.Column(
            "locale",
            sa.String(length=35),
            server_default=sa.text("'zh-CN'"),
            nullable=False,
        ),
        sa.Column(
            "home_currency",
            sa.String(length=3),
            server_default=sa.text("'JPY'"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(identity_subject) BETWEEN 1 AND 255",
            name=op.f("ck_users_identity_subject_length"),
        ),
        sa.CheckConstraint(
            "display_name IS NULL OR length(trim(display_name)) BETWEEN 1 AND 100",
            name=op.f("ck_users_display_name_length"),
        ),
        sa.CheckConstraint(
            "length(locale) BETWEEN 2 AND 35",
            name=op.f("ck_users_locale_length"),
        ),
        _currency_constraint("home_currency", name="ck_users_home_currency_format"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint(
            "identity_subject",
            name=op.f("uq_users_identity_subject"),
        ),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )

    op.create_table(
        "trips",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("destination_text", sa.String(length=500), nullable=False),
        sa.Column("destination_place_id", sa.String(length=255), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("budget_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("party_size", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "ready",
                "archived",
                name="trip_status",
                native_enum=False,
                create_constraint=False,
            ),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column(
            "pace",
            sa.Enum(
                "slow",
                "moderate",
                "active",
                name="trip_pace",
                native_enum=False,
                create_constraint=False,
            ),
            server_default=sa.text("'moderate'"),
            nullable=False,
        ),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("special_requirements", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(title)) BETWEEN 1 AND 200",
            name=op.f("ck_trips_title_length"),
        ),
        sa.CheckConstraint(
            "length(trim(destination_text)) BETWEEN 1 AND 500",
            name=op.f("ck_trips_destination_text_length"),
        ),
        sa.CheckConstraint(
            "destination_place_id IS NULL OR length(trim(destination_place_id)) BETWEEN 1 AND 255",
            name=op.f("ck_trips_destination_place_id_length"),
        ),
        sa.CheckConstraint(
            "start_date <= end_date",
            name=op.f("ck_trips_date_order"),
        ),
        sa.CheckConstraint(
            _MigrationTripDateSpanIsWithinLimit(),
            name=op.f("ck_trips_date_span"),
        ),
        sa.CheckConstraint(
            "budget_minor >= 0",
            name=op.f("ck_trips_budget_nonnegative"),
        ),
        _currency_constraint("currency", name="ck_trips_currency_format"),
        sa.CheckConstraint(
            f"party_size BETWEEN 1 AND {MAX_PARTY_SIZE}",
            name=op.f("ck_trips_party_size_range"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'ready', 'archived')",
            name=op.f("ck_trips_trip_status"),
        ),
        sa.CheckConstraint(
            "pace IN ('slow', 'moderate', 'active')",
            name=op.f("ck_trips_trip_pace"),
        ),
        sa.CheckConstraint(
            "length(trim(timezone)) BETWEEN 1 AND 64",
            name=op.f("ck_trips_timezone_length"),
        ),
        sa.CheckConstraint(
            "special_requirements IS NULL OR length(trim(special_requirements)) BETWEEN 1 AND 2000",
            name=op.f("ck_trips_special_requirements_length"),
        ),
        sa.CheckConstraint(
            "revision >= 1",
            name=op.f("ck_trips_revision_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_trips_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trips")),
    )
    op.create_index(op.f("ix_trips_owner_id"), "trips", ["owner_id"], unique=False)

    op.create_table(
        "trip_participants",
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column(
            "age_group",
            sa.Enum(
                "infant",
                "child",
                "adult",
                "senior",
                name="participant_age_group",
                native_enum=False,
                create_constraint=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "mobility_profile",
            sa.String(length=100),
            server_default=sa.text("'standard'"),
            nullable=False,
        ),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(mobility_profile)) BETWEEN 1 AND 100",
            name=op.f("ck_trip_participants_mobility_profile_length"),
        ),
        sa.CheckConstraint(
            f"count BETWEEN 1 AND {MAX_PARTY_SIZE}",
            name=op.f("ck_trip_participants_count_range"),
        ),
        sa.CheckConstraint(
            "age_group IN ('infant', 'child', 'adult', 'senior')",
            name=op.f("ck_trip_participants_participant_age_group"),
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
            name=op.f("fk_trip_participants_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trip_participants")),
        sa.UniqueConstraint(
            "trip_id",
            "age_group",
            "mobility_profile",
            name=op.f("uq_trip_participants_group"),
        ),
    )
    op.create_index(
        op.f("ix_trip_participants_trip_id"),
        "trip_participants",
        ["trip_id"],
        unique=False,
    )

    op.create_table(
        "trip_preferences",
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False),
        sa.Column(
            "weight",
            sa.Numeric(precision=3, scale=2),
            server_default=sa.text("'1.00'"),
            nullable=False,
        ),
        sa.Column(
            "hard_constraint",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(category)) BETWEEN 1 AND 50",
            name=op.f("ck_trip_preferences_category_length"),
        ),
        sa.CheckConstraint(
            "length(trim(value)) BETWEEN 1 AND 255",
            name=op.f("ck_trip_preferences_value_length"),
        ),
        sa.CheckConstraint(
            "weight BETWEEN 0 AND 1",
            name=op.f("ck_trip_preferences_weight_range"),
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"],
            ["trips.id"],
            name=op.f("fk_trip_preferences_trip_id_trips"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trip_preferences")),
        sa.UniqueConstraint(
            "trip_id",
            "category",
            "value",
            name=op.f("uq_trip_preferences_category_value"),
        ),
    )
    op.create_index(
        op.f("ix_trip_preferences_trip_id"),
        "trip_preferences",
        ["trip_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove the complete trip-requirement aggregate in dependency order."""
    op.drop_index(op.f("ix_trip_preferences_trip_id"), table_name="trip_preferences")
    op.drop_table("trip_preferences")
    op.drop_index(op.f("ix_trip_participants_trip_id"), table_name="trip_participants")
    op.drop_table("trip_participants")
    op.drop_index(op.f("ix_trips_owner_id"), table_name="trips")
    op.drop_table("trips")
    op.drop_table("users")
