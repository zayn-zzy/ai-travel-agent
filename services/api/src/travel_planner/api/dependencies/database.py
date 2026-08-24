"""FastAPI dependencies for database-backed use cases."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from travel_planner.persistence.database import Database


def get_database(request: Request) -> Database:
    """Return the database runtime owned by the application lifespan."""
    database = request.app.state.database
    if not isinstance(database, Database):
        raise RuntimeError("Application database is not configured")
    return database


async def get_database_session(
    database: Annotated[Database, Depends(get_database)],
) -> AsyncIterator[AsyncSession]:
    """Provide one transaction-scoped session to a request use case."""
    async with database.transaction() as session:
        yield session


# Function scope finalizes commit/rollback before FastAPI sends the response, so
# a commit failure still goes through the application's normal error boundary.
DatabaseSession = Annotated[
    AsyncSession,
    Depends(get_database_session, scope="function"),
]
