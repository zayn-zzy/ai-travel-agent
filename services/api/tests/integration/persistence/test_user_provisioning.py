"""Production-dialect concurrency coverage for first-login provisioning."""

import asyncio

from alembic import command
from helpers import empty_postgresql_database
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine
from test_migrations import alembic_config

from travel_planner.domains.trips.repository import find_or_create_user
from travel_planner.persistence.database import Database
from travel_planner.persistence.models import User


def test_same_subject_is_atomically_provisioned_by_concurrent_postgresql_requests() -> None:
    """Two first requests converge on one internal user instead of returning 500."""

    async def exercise(database_url: str) -> tuple[set[object], int]:
        database = Database(create_async_engine(database_url))

        async def provision() -> object:
            async with database.transaction() as session:
                user = await find_or_create_user(
                    session,
                    identity_subject="cognito|simultaneous-first-login",
                    display_name="traveler",
                )
                return user.id

        try:
            user_ids = set(await asyncio.gather(provision(), provision()))
            async with database.transaction() as session:
                count = await session.scalar(select(func.count()).select_from(User))
            return user_ids, int(count or 0)
        finally:
            await database.dispose()

    with empty_postgresql_database() as database_url:
        command.upgrade(alembic_config(database_url), "head")
        user_ids, count = asyncio.run(exercise(database_url))

    assert len(user_ids) == 1
    assert count == 1
