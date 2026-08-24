"""Production-dialect integration tests for the transaction boundary."""

import asyncio

import pytest
from helpers import empty_postgresql_database
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from travel_planner.persistence.database import Database


def test_transaction_boundary_commits_and_rolls_back_on_postgresql() -> None:
    """Committed writes persist while a failed use case leaves no partial write."""

    async def exercise(database_url: str) -> list[str]:
        engine = create_async_engine(database_url)
        database = Database(engine)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("CREATE TABLE transaction_probe (value TEXT NOT NULL)")
                )

            async with database.transaction() as session:
                await session.execute(
                    text("INSERT INTO transaction_probe (value) VALUES ('committed')")
                )

            with pytest.raises(RuntimeError, match="reject this unit of work"):
                async with database.transaction() as session:
                    await session.execute(
                        text("INSERT INTO transaction_probe (value) VALUES ('rolled-back')")
                    )
                    raise RuntimeError("reject this unit of work")

            async with engine.connect() as connection:
                rows = await connection.execute(
                    text("SELECT value FROM transaction_probe ORDER BY value")
                )
                return list(rows.scalars())
        finally:
            await database.dispose()

    with empty_postgresql_database() as database_url:
        assert asyncio.run(exercise(database_url)) == ["committed"]
