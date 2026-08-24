"""SQLAlchemy engine, session factory, and transaction boundary."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import anyio
from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable

    from travel_planner.core.config import Settings

POSTGRESQL_DRIVERS = frozenset({"postgres", "postgresql", "postgresql+psycopg"})
logger = logging.getLogger(__name__)


async def _run_cleanup(operation: Awaitable[None]) -> None:
    """Finish cleanup despite AnyIO or native asyncio cancellation."""
    native_cancellation: asyncio.CancelledError | None = None

    # CancelScope handles AnyIO's level cancellation. asyncio.shield plus the
    # loop handles direct Task.cancel() calls without abandoning cleanup in a
    # detached task or racing close against rollback.
    with anyio.CancelScope(shield=True):
        cleanup_task = asyncio.ensure_future(operation)
        while not cleanup_task.done():
            try:
                await asyncio.shield(cleanup_task)
            except asyncio.CancelledError as error:
                native_cancellation = error
        cleanup_task.result()

    if native_cancellation is not None:
        raise native_cancellation


def make_sqlalchemy_url(database_url: str) -> URL:
    """Return a psycopg3 SQLAlchemy URL without exposing its password."""
    url = make_url(database_url)
    if url.drivername not in POSTGRESQL_DRIVERS:
        raise ValueError("database URL must use PostgreSQL with psycopg")
    return url.set(drivername="postgresql+psycopg")


class Database:
    """Own the process-wide pool and create one session per transaction."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.session_factory = async_sessionmaker(
            bind=engine,
            autoflush=False,
            expire_on_commit=False,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> Database:
        """Build the application pool from validated runtime settings."""
        engine = create_async_engine(
            make_sqlalchemy_url(settings.database_url.get_secret_value()),
            pool_pre_ping=True,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout_seconds,
            pool_recycle=settings.database_pool_recycle_seconds,
            pool_use_lifo=True,
        )
        return cls(engine)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[AsyncSession]:
        """Commit one unit of work or roll it back when its caller fails."""
        session = self.session_factory()
        primary_error: BaseException | None = None
        try:
            yield session
            await session.commit()
        except BaseException as error:
            primary_error = error
            try:
                await _run_cleanup(session.rollback())
            except BaseException as cleanup_error:
                logger.error(
                    "database transaction rollback failed (%s)",
                    type(cleanup_error).__name__,
                )
            raise
        finally:
            try:
                await _run_cleanup(session.close())
            except BaseException as cleanup_error:
                if primary_error is None:
                    raise
                logger.error(
                    "database session close failed (%s)",
                    type(cleanup_error).__name__,
                )

    async def dispose(self) -> None:
        """Close every idle pooled connection during process shutdown."""
        await self.engine.dispose()
