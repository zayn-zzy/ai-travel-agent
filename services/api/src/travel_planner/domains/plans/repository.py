"""Owner-scoped reads for plans and immutable plan versions."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from travel_planner.persistence.models import Trip
from travel_planner.persistence.planning_models import (
    CostItem,
    ItineraryDay,
    Plan,
    PlanningJob,
    PlanningJobStatus,
    PlanningJobType,
    PlanSourceCitation,
    PlanVersion,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


_VERSION_GRAPH_OPTIONS = (
    selectinload(PlanVersion.days).selectinload(ItineraryDay.items),
    selectinload(PlanVersion.cost_items).joinedload(CostItem.source),
    selectinload(PlanVersion.citations).joinedload(PlanSourceCitation.source),
)


async def get_owned_plan(
    session: AsyncSession,
    *,
    plan_id: UUID,
    owner_id: UUID,
    for_update: bool = False,
) -> Plan | None:
    """Return a plan only when reached through its owning trip."""
    statement = (
        select(Plan)
        .join(Trip, Trip.id == Plan.trip_id)
        .where(Plan.id == plan_id, Trip.owner_id == owner_id)
    )
    if for_update:
        statement = statement.with_for_update()
    return cast("Plan | None", await session.scalar(statement))


async def get_plan_by_trip(
    session: AsyncSession,
    *,
    trip_id: UUID,
    for_update: bool = False,
) -> Plan | None:
    """Load the one plan aggregate assigned to a trip."""
    statement = select(Plan).where(Plan.trip_id == trip_id)
    if for_update:
        statement = statement.with_for_update()
    return cast("Plan | None", await session.scalar(statement))


async def get_latest_plan_job(session: AsyncSession, *, plan_id: UUID) -> PlanningJob | None:
    """Load the newest job used for polling links and plan state."""
    return cast(
        "PlanningJob | None",
        await session.scalar(
            select(PlanningJob)
            .where(PlanningJob.plan_id == plan_id)
            .order_by(PlanningJob.created_at.desc(), PlanningJob.id.desc())
            .limit(1)
        ),
    )


async def get_active_plan_job(session: AsyncSession, *, plan_id: UUID) -> PlanningJob | None:
    """Return queued/running work, which is unique at the application boundary."""
    return cast(
        "PlanningJob | None",
        await session.scalar(
            select(PlanningJob)
            .where(
                PlanningJob.plan_id == plan_id,
                PlanningJob.status.in_((PlanningJobStatus.QUEUED, PlanningJobStatus.RUNNING)),
            )
            .order_by(PlanningJob.created_at.desc(), PlanningJob.id.desc())
            .limit(1)
        ),
    )


async def get_idempotent_job(
    session: AsyncSession,
    *,
    owner_id: UUID,
    job_type: PlanningJobType,
    idempotency_key: str,
) -> PlanningJob | None:
    """Find a prior request by the database uniqueness identity."""
    return cast(
        "PlanningJob | None",
        await session.scalar(
            select(PlanningJob)
            .options(joinedload(PlanningJob.plan))
            .where(
                PlanningJob.requested_by == owner_id,
                PlanningJob.type == job_type,
                PlanningJob.idempotency_key == idempotency_key,
            )
        ),
    )


async def list_owned_plan_versions(
    session: AsyncSession,
    *,
    plan_id: UUID,
    owner_id: UUID,
    before_version_no: int | None,
    limit: int,
) -> tuple[Sequence[PlanVersion], int | None] | None:
    """List newest immutable versions or return None for an invisible plan."""
    if await get_owned_plan(session, plan_id=plan_id, owner_id=owner_id) is None:
        return None
    filters = [PlanVersion.plan_id == plan_id]
    if before_version_no is not None:
        filters.append(PlanVersion.version_no < before_version_no)
    versions = list(
        (
            await session.scalars(
                select(PlanVersion)
                .where(*filters)
                .order_by(PlanVersion.version_no.desc())
                .limit(limit + 1)
            )
        ).all()
    )
    next_cursor = versions[limit - 1].version_no if len(versions) > limit else None
    return versions[:limit], next_cursor


async def get_owned_plan_version(
    session: AsyncSession,
    *,
    plan_id: UUID,
    version_no: int,
    owner_id: UUID,
) -> PlanVersion | None:
    """Load a complete immutable graph through plan ownership."""
    return cast(
        "PlanVersion | None",
        await session.scalar(
            select(PlanVersion)
            .join(Plan, Plan.id == PlanVersion.plan_id)
            .join(Trip, Trip.id == Plan.trip_id)
            .options(*_VERSION_GRAPH_OPTIONS)
            .where(
                PlanVersion.plan_id == plan_id,
                PlanVersion.version_no == version_no,
                Trip.owner_id == owner_id,
            )
        ),
    )


async def get_version_by_job(
    session: AsyncSession,
    *,
    job_id: UUID,
) -> PlanVersion | None:
    """Find a previously published version for at-least-once worker replay."""
    return cast(
        "PlanVersion | None",
        await session.scalar(select(PlanVersion).where(PlanVersion.job_id == job_id)),
    )


__all__ = [
    "get_active_plan_job",
    "get_idempotent_job",
    "get_latest_plan_job",
    "get_owned_plan",
    "get_owned_plan_version",
    "get_plan_by_trip",
    "get_version_by_job",
    "list_owned_plan_versions",
]
