"""Tests for the pooled database runtime and transaction boundary."""

import asyncio
import logging
from typing import cast
from unittest.mock import MagicMock, patch

import anyio
import pytest
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from travel_planner.core.config import Settings
from travel_planner.persistence.database import Database, make_sqlalchemy_url


def test_make_sqlalchemy_url_selects_psycopg_without_exposing_password() -> None:
    """A plain service DSN cannot make SQLAlchemy import psycopg2 or leak credentials."""
    password = "never-render-this-password"

    url = make_sqlalchemy_url(f"postgresql://api:{password}@database:5432/travel")

    assert url.drivername == "postgresql+psycopg"
    assert url.database == "travel"
    assert url.password == password
    assert password not in repr(url)
    assert password not in str(url)


@pytest.mark.parametrize(
    "database_url",
    ["sqlite:///travel.db", "mysql://api:password@database/travel"],
)
def test_make_sqlalchemy_url_rejects_other_database_families(database_url: str) -> None:
    """The production engine cannot silently switch away from PostgreSQL."""
    with pytest.raises(ValueError, match="PostgreSQL with psycopg"):
        make_sqlalchemy_url(database_url)


def test_database_from_settings_configures_a_bounded_pool() -> None:
    """Every application process uses the reviewed queue-pool limits."""
    settings = Settings(
        environment="test",
        database_pool_size=7,
        database_max_overflow=3,
        database_pool_timeout_seconds=4.5,
        database_pool_recycle_seconds=900,
    )
    engine = cast("AsyncEngine", MagicMock(spec=AsyncEngine))

    with patch(
        "travel_planner.persistence.database.create_async_engine",
        return_value=engine,
    ) as create_engine_mock:
        database = Database.from_settings(settings)

    assert database.engine is engine
    called_url = create_engine_mock.call_args.args[0]
    assert isinstance(called_url, URL)
    assert called_url.drivername == "postgresql+psycopg"
    assert create_engine_mock.call_args.kwargs == {
        "pool_pre_ping": True,
        "pool_size": 7,
        "max_overflow": 3,
        "pool_timeout": 4.5,
        "pool_recycle": 900,
        "pool_use_lifo": True,
    }


class FakeSession:
    """Minimal session double used to prove transaction outcomes and cleanup."""

    def __init__(
        self,
        *,
        commit_error: BaseException | None = None,
        rollback_error: BaseException | None = None,
        close_error: BaseException | None = None,
    ) -> None:
        self.commit_error = commit_error
        self.rollback_error = rollback_error
        self.close_error = close_error
        self.commit_calls = 0
        self.rollback_calls = 0
        self.close_calls = 0

    async def commit(self) -> None:
        self.commit_calls += 1
        if self.commit_error is not None:
            raise self.commit_error

    async def rollback(self) -> None:
        self.rollback_calls += 1
        if self.rollback_error is not None:
            raise self.rollback_error

    async def close(self) -> None:
        self.close_calls += 1
        if self.close_error is not None:
            raise self.close_error


def database_with_fake_session(fake_session: FakeSession) -> Database:
    """Build a database runtime whose session factory returns the supplied double."""
    engine = cast("AsyncEngine", MagicMock(spec=AsyncEngine))
    database = Database(engine)

    def make_session() -> AsyncSession:
        return cast("AsyncSession", fake_session)

    database.session_factory = cast("async_sessionmaker[AsyncSession]", make_session)
    return database


def test_transaction_commits_and_closes_a_successful_unit_of_work() -> None:
    """A successful use case receives one session and commits exactly once."""
    fake_session = FakeSession()
    database = database_with_fake_session(fake_session)
    yielded_session = cast("AsyncSession", fake_session)

    async def exercise() -> None:
        async with database.transaction() as session:
            assert session is yielded_session

    asyncio.run(exercise())

    assert fake_session.commit_calls == 1
    assert fake_session.rollback_calls == 0
    assert fake_session.close_calls == 1


def test_transaction_rolls_back_closes_and_preserves_caller_exception() -> None:
    """A failed use case rolls back without replacing its domain error."""
    fake_session = FakeSession()
    database = database_with_fake_session(fake_session)

    async def exercise() -> None:
        with pytest.raises(LookupError, match="domain failure"):
            async with database.transaction():
                raise LookupError("domain failure")

    asyncio.run(exercise())

    assert fake_session.commit_calls == 0
    assert fake_session.rollback_calls == 1
    assert fake_session.close_calls == 1


def test_transaction_rolls_back_and_closes_when_commit_fails() -> None:
    """A database commit failure still releases the session deterministically."""
    fake_session = FakeSession(commit_error=RuntimeError("commit failed"))
    database = database_with_fake_session(fake_session)

    async def exercise() -> None:
        with pytest.raises(RuntimeError, match="commit failed"):
            async with database.transaction():
                pass

    asyncio.run(exercise())

    assert fake_session.commit_calls == 1
    assert fake_session.rollback_calls == 1
    assert fake_session.close_calls == 1


class CheckpointCleanupSession(FakeSession):
    """Session double whose cleanup exposes AnyIO cancellation checkpoints."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[str] = []

    async def rollback(self) -> None:
        self.rollback_calls += 1
        self.events.append("rollback-start")
        await anyio.sleep(0)
        self.events.append("rollback-end")

    async def close(self) -> None:
        self.close_calls += 1
        self.events.append("close-start")
        await anyio.sleep(0)
        self.events.append("close-end")


def test_transaction_finishes_cleanup_under_anyio_level_cancellation() -> None:
    """A cancelled request cannot interrupt rollback or connection return."""

    async def exercise() -> CheckpointCleanupSession:
        fake_session = CheckpointCleanupSession()
        database = database_with_fake_session(fake_session)

        with anyio.CancelScope() as cancel_scope:
            async with database.transaction():
                cancel_scope.cancel()
                await anyio.sleep(0)
        return fake_session

    fake_session = anyio.run(exercise)

    assert fake_session.events == [
        "rollback-start",
        "rollback-end",
        "close-start",
        "close-end",
    ]
    assert fake_session.commit_calls == 0
    assert fake_session.rollback_calls == 1
    assert fake_session.close_calls == 1


class BlockingCloseSession(FakeSession):
    """Session double used to cancel a native asyncio task during close."""

    def __init__(self) -> None:
        super().__init__()
        self.close_started = asyncio.Event()
        self.allow_close = asyncio.Event()

    async def close(self) -> None:
        self.close_started.set()
        await self.allow_close.wait()
        self.close_calls += 1


def test_transaction_finishes_close_and_propagates_native_task_cancellation() -> None:
    """Direct Task.cancel is delayed for cleanup and then remains observable."""

    async def exercise() -> BlockingCloseSession:
        fake_session = BlockingCloseSession()
        database = database_with_fake_session(fake_session)

        async def use_database() -> None:
            async with database.transaction():
                pass

        task = asyncio.create_task(use_database())
        await fake_session.close_started.wait()
        task.cancel()
        fake_session.allow_close.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        return fake_session

    fake_session = asyncio.run(exercise())

    assert fake_session.commit_calls == 1
    assert fake_session.rollback_calls == 0
    assert fake_session.close_calls == 1


def test_cleanup_failures_do_not_replace_or_leak_the_primary_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rollback/close failures are typed safely while the domain error survives."""
    secret = "never-log-this-cleanup-secret"
    fake_session = FakeSession(
        rollback_error=RuntimeError(f"rollback failed: {secret}"),
        close_error=RuntimeError(f"close failed: {secret}"),
    )
    database = database_with_fake_session(fake_session)

    async def exercise() -> None:
        with pytest.raises(LookupError, match="primary domain failure"):
            async with database.transaction():
                raise LookupError("primary domain failure")

    with caplog.at_level(logging.ERROR):
        asyncio.run(exercise())

    assert fake_session.rollback_calls == 1
    assert fake_session.close_calls == 1
    assert caplog.text.count("(RuntimeError)") == 2
    assert secret not in caplog.text
