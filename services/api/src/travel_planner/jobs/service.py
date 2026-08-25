"""Owner-scoped job polling, cancellation, and event mapping."""

from __future__ import annotations

from typing import TYPE_CHECKING

from travel_planner.api.schemas.jobs import (
    JobEventData,
    JobEventResponse,
    JobResponse,
)
from travel_planner.jobs.errors import (
    JobCancellationConflictError,
    JobNotFoundError,
)
from travel_planner.jobs.models import TERMINAL_JOB_STATUSES
from travel_planner.jobs.repository import (
    get_latest_job_event,
    get_owned_job,
    request_cancellation,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

    from travel_planner.persistence.models import User
    from travel_planner.persistence.planning_models import PlanningJobEvent


async def get_job_response(
    session: AsyncSession,
    *,
    owner: User,
    job_id: UUID,
) -> JobResponse:
    """Return polling state with the newest sanitized event."""
    job = await get_owned_job(session, job_id=job_id, owner_id=owner.id)
    if job is None:
        raise JobNotFoundError
    latest = await get_latest_job_event(session, job_id=job.id)
    latest_response = event_to_response(latest) if latest is not None else None
    return JobResponse(
        id=job.id,
        plan_id=job.plan_id,
        type=job.type,
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        cancel_requested=job.cancel_requested_at is not None,
        error_code=job.error_code,
        latest_event_id=latest.sequence if latest is not None else None,
        latest_event=latest_response,
        question_codes=(
            latest_response.payload.question_codes
            if latest_response is not None and latest_response.payload.question_codes
            else ()
        ),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


async def cancel_job(
    session: AsyncSession,
    *,
    owner: User,
    job_id: UUID,
) -> JobResponse:
    """Cancel queued work or request cooperative cancellation of running work."""
    job = await get_owned_job(
        session,
        job_id=job_id,
        owner_id=owner.id,
        for_update=True,
    )
    if job is None:
        raise JobNotFoundError
    if job.status in TERMINAL_JOB_STATUSES:
        raise JobCancellationConflictError
    await request_cancellation(session, job=job)
    latest = await get_latest_job_event(session, job_id=job.id)
    latest_response = event_to_response(latest) if latest is not None else None
    return JobResponse(
        id=job.id,
        plan_id=job.plan_id,
        type=job.type,
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        cancel_requested=job.cancel_requested_at is not None,
        error_code=job.error_code,
        latest_event_id=latest.sequence if latest is not None else None,
        latest_event=latest_response,
        question_codes=(),
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def event_to_response(event: PlanningJobEvent) -> JobEventResponse:
    """Map only the schema-bounded event payload to the public API."""
    return JobEventResponse(
        id=event.sequence,
        type=event.event_type,
        status=event.status,
        stage=event.stage,
        progress=event.progress,
        created_at=event.created_at,
        payload=JobEventData.model_validate(event.payload),
    )


__all__ = ["cancel_job", "event_to_response", "get_job_response"]
