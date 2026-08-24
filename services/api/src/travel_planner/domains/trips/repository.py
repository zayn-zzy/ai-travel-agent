"""SQLAlchemy persistence operations for trip requirements."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import selectinload

from travel_planner.persistence.models import Trip, TripStatus, User

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

_TRIP_LOAD_OPTIONS = (
    selectinload(Trip.participants),
    selectinload(Trip.preferences),
)


async def find_user_by_subject(session: AsyncSession, subject: str) -> User | None:
    """Find the application profile for one verified identity subject."""
    return cast(
        "User | None",
        await session.scalar(select(User).where(User.identity_subject == subject)),
    )


async def find_or_create_user(
    session: AsyncSession,
    *,
    identity_subject: str,
    display_name: str | None,
) -> User:
    """Atomically provision one identity subject without storing credentials."""
    existing = await find_user_by_subject(session, identity_subject)
    if existing is not None:
        return existing

    values = {
        "display_name": display_name,
        "id": uuid4(),
        "identity_subject": identity_subject,
    }
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        await session.execute(
            postgresql_insert(User)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[User.identity_subject])
        )
    elif dialect_name == "sqlite":
        await session.execute(
            sqlite_insert(User)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[User.identity_subject])
        )
    else:  # pragma: no cover - application settings support PostgreSQL and tests use SQLite
        raise RuntimeError("user provisioning requires PostgreSQL or SQLite")
    user = await find_user_by_subject(session, identity_subject)
    if user is None:  # pragma: no cover - the upsert and lookup share one transaction
        raise RuntimeError("provisioned user could not be loaded")
    return user


async def add_trip(session: AsyncSession, trip: Trip) -> Trip:
    """Persist and reload one complete trip aggregate without committing."""
    session.add(trip)
    await session.flush()
    loaded = await get_owned_trip(session, trip_id=trip.id, owner_id=trip.owner_id)
    if loaded is None:  # pragma: no cover - a flushed row must be readable in its transaction
        raise RuntimeError("flushed trip could not be reloaded")
    return loaded


async def get_owned_trip(
    session: AsyncSession,
    *,
    trip_id: UUID,
    owner_id: UUID,
    for_update: bool = False,
) -> Trip | None:
    """Load a trip only through its internal owner identifier."""
    statement = (
        select(Trip)
        .options(*_TRIP_LOAD_OPTIONS)
        .where(Trip.id == trip_id, Trip.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update()
    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def list_owned_trips(
    session: AsyncSession,
    *,
    owner_id: UUID,
    cursor: UUID | None,
    limit: int,
    include_archived: bool,
) -> tuple[list[Trip], UUID | None] | None:
    """Return a stable newest-first cursor page, or None for an invalid cursor."""
    filters = [Trip.owner_id == owner_id]
    if not include_archived:
        filters.append(Trip.status != TripStatus.ARCHIVED)

    if cursor is not None:
        cursor_statement = select(Trip.created_at, Trip.id).where(Trip.id == cursor, *filters)
        cursor_row = (await session.execute(cursor_statement)).one_or_none()
        if cursor_row is None:
            return None
        filters.append(
            or_(
                Trip.created_at < cursor_row.created_at,
                and_(Trip.created_at == cursor_row.created_at, Trip.id < cursor_row.id),
            )
        )

    statement = (
        select(Trip)
        .options(*_TRIP_LOAD_OPTIONS)
        .where(*filters)
        .order_by(Trip.created_at.desc(), Trip.id.desc())
        .limit(limit + 1)
    )
    rows = list((await session.execute(statement)).scalars().all())
    next_cursor = rows[limit - 1].id if len(rows) > limit else None
    return rows[:limit], next_cursor
