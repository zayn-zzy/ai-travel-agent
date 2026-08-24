"""Alembic runtime configuration for the application schema."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import URL, Connection, create_engine, make_url, pool

from travel_planner.core.config import Settings
from travel_planner.persistence import Base
from travel_planner.persistence.database import make_sqlalchemy_url

config = context.config

if config.config_file_name is not None:
    # Alembic may run in the API test process; keep application loggers active.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def get_database_url() -> URL:
    """Resolve a secret-safe engine URL from settings or a test override."""
    override = config.attributes.get("database_url")
    if isinstance(override, URL):
        return override
    if isinstance(override, str):
        # Programmatic tests may inject a disposable SQLite database. Runtime
        # configuration still passes through the PostgreSQL-only Settings model.
        parsed_override = make_url(override)
        if parsed_override.drivername.startswith("sqlite"):
            return parsed_override
        return make_sqlalchemy_url(override)
    return make_sqlalchemy_url(Settings().database_url.get_secret_value())


def configure_context(connection: Connection) -> None:
    """Configure migration comparison and execute the current revision chain."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_server_default=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline() -> None:
    """Render SQL without opening a database connection."""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_server_default=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations with a short-lived, unpooled synchronous connection."""
    supplied_connection = config.attributes.get("connection")
    if isinstance(supplied_connection, Connection):
        configure_context(supplied_connection)
        return

    connectable = create_engine(get_database_url(), poolclass=pool.NullPool)
    try:
        with connectable.connect() as connection:
            configure_context(connection)
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
