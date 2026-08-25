"""Schema acceptance for canonical place and source revision 0003."""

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
PLACE_TABLES = {
    "places",
    "place_provider_references",
    "sources",
    "place_source_citations",
}


def test_place_source_migration_is_portable_and_reversible_on_sqlite(tmp_path: Path) -> None:
    """SQLite validates structure only; production geography semantics use PostGIS."""
    database_url = f"sqlite:///{tmp_path / 'place-source.sqlite3'}"
    config = Config(str(ALEMBIC_CONFIG))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")

    engine = create_engine(database_url, poolclass=NullPool)
    try:
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) >= PLACE_TABLES
        columns = {column["name"]: column for column in inspector.get_columns("places")}
        assert "TEXT" in str(columns["location"]["type"])
        assert columns["categories_json"]["nullable"] is False
        source_columns = {column["name"]: column for column in inspector.get_columns("sources")}
        assert source_columns["storage_policy"]["nullable"] is False
        assert {index["name"] for index in inspector.get_indexes("places")} == {
            "ix_places_location_gist"
        }
        reference_fks = inspector.get_foreign_keys("place_provider_references")
        citation_fks = inspector.get_foreign_keys("place_source_citations")
        assert reference_fks[0]["options"].get("ondelete") == "CASCADE"
        assert {foreign_key["options"].get("ondelete") for foreign_key in citation_fks} == {
            "CASCADE"
        }

        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    # This production-only constraint calls PostGIS functions
                    # and is deliberately absent from the SQLite DDL variant.
                    "include_object": lambda _object, name, _type, _reflected, _compare: (
                        name != "ck_places_location_coordinates_match"
                    ),
                },
            )
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()

    command.downgrade(config, "0002_core_travel_models")
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        assert PLACE_TABLES.isdisjoint(inspect(engine).get_table_names())
    finally:
        engine.dispose()
