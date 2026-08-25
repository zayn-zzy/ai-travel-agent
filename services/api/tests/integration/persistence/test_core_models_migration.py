"""Schema-contract tests for the core travel model migration."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool

from travel_planner.persistence import Base

API_ROOT = Path(__file__).resolve().parents[3]
ALEMBIC_CONFIG = API_ROOT / "alembic.ini"
CORE_TABLES = {"users", "trips", "trip_participants", "trip_preferences"}


def test_core_travel_migration_matches_the_sqlite_schema_contract(tmp_path: Path) -> None:
    """Revision 0002 creates portable constraints, cascades, indexes, and defaults."""
    database_url = f"sqlite:///{tmp_path / 'core-models.sqlite3'}"
    config = Config(str(ALEMBIC_CONFIG))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")

    engine = create_engine(database_url, poolclass=NullPool)
    try:
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) >= CORE_TABLES

        user_columns = {column["name"]: column for column in inspector.get_columns("users")}
        assert user_columns["identity_subject"]["nullable"] is False
        assert user_columns["email"]["nullable"] is True
        assert user_columns["created_at"]["nullable"] is False
        assert user_columns["updated_at"]["nullable"] is False

        trip_columns = {column["name"]: column for column in inspector.get_columns("trips")}
        assert trip_columns["destination_place_id"]["nullable"] is True
        assert trip_columns["budget_minor"]["nullable"] is False
        assert trip_columns["revision"]["default"] == "1"
        assert "moderate" in str(trip_columns["pace"]["default"])

        user_uniques = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("users")
        }
        assert {("identity_subject",), ("email",)} <= user_uniques

        participant_uniques = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("trip_participants")
        }
        assert ("trip_id", "age_group", "mobility_profile") in participant_uniques

        preference_uniques = {
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("trip_preferences")
        }
        assert ("trip_id", "category", "value") in preference_uniques

        for table_name in ("trips", "trip_participants", "trip_preferences"):
            foreign_keys = inspector.get_foreign_keys(table_name)
            assert len(foreign_keys) == 1
            assert foreign_keys[0]["options"].get("ondelete") == "CASCADE"

        trip_checks = {
            constraint["name"] for constraint in inspector.get_check_constraints("trips")
        }
        assert {
            "ck_trips_budget_nonnegative",
            "ck_trips_currency_format",
            "ck_trips_date_order",
            "ck_trips_date_span",
            "ck_trips_party_size_range",
            "ck_trips_special_requirements_length",
            "ck_trips_trip_pace",
            "ck_trips_trip_status",
        } <= trip_checks

        assert {index["name"] for index in inspector.get_indexes("trips")} == {"ix_trips_owner_id"}

        with engine.connect() as connection:
            migration_context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    # T206 adds a PostGIS-only coordinate consistency check;
                    # the SQLite structural variant cannot compile ST_X/ST_Y.
                    "include_object": lambda _object, name, _type, _reflected, _compare: (
                        name != "ck_places_location_coordinates_match"
                    ),
                },
            )
            assert compare_metadata(migration_context, Base.metadata) == []
    finally:
        engine.dispose()

    command.downgrade(config, "0001_database_foundation")
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        assert CORE_TABLES.isdisjoint(inspect(engine).get_table_names())
    finally:
        engine.dispose()
