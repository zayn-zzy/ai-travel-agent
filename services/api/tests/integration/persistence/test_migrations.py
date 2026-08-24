"""Executable acceptance tests for the Alembic revision chain."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from helpers import empty_postgresql_database
from sqlalchemy import create_engine, inspect
from sqlalchemy.pool import NullPool

API_ROOT = Path(__file__).resolve().parents[3]
ALEMBIC_CONFIG = API_ROOT / "alembic.ini"
NON_APPLICATION_TABLES = {"alembic_version", "spatial_ref_sys"}


def alembic_config(database_url: str) -> Config:
    """Build an Alembic config with a non-persistent disposable URL override."""
    config = Config(str(ALEMBIC_CONFIG))
    config.attributes["database_url"] = database_url
    return config


def current_revision(database_url: str) -> str | None:
    """Read the database revision without invoking the Alembic CLI formatter."""
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def application_tables(database_url: str) -> set[str]:
    """Return application tables while ignoring migration and PostGIS internals."""
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        return set(inspect(engine).get_table_names()) - NON_APPLICATION_TABLES
    finally:
        engine.dispose()


def assert_migration_round_trip(database_url: str) -> None:
    """Upgrade, fully downgrade, and upgrade the single migration head."""
    config = alembic_config(database_url)
    revisions = ScriptDirectory.from_config(config)
    heads = revisions.get_heads()
    assert len(heads) == 1
    assert revisions.get_revision("0001_database_foundation") is not None
    head = heads[0]
    original_tables = application_tables(database_url)
    assert current_revision(database_url) is None

    command.upgrade(config, "head")
    assert current_revision(database_url) == head

    command.downgrade(config, "base")
    assert current_revision(database_url) is None
    assert application_tables(database_url) == original_tables

    command.upgrade(config, "head")
    assert current_revision(database_url) == head


def test_migrations_upgrade_and_downgrade_an_empty_sqlite_database(
    tmp_path: Path,
) -> None:
    """The revision chain always gets a fast, isolated round-trip acceptance test."""
    database_url = f"sqlite:///{tmp_path / 'migration-acceptance.sqlite3'}"

    assert_migration_round_trip(database_url)


def test_migrations_upgrade_and_downgrade_an_empty_postgresql_database() -> None:
    """The production dialect passes the same round trip on a newly created database."""
    with empty_postgresql_database() as database_url:
        assert application_tables(database_url) == set()
        assert_migration_round_trip(database_url)
