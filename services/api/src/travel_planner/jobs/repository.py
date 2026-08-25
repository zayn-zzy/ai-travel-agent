"""PostgreSQL-backed authoritative queue and resumable event persistence."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, cast

from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import contains_eager

from travel_planner.jobs.models import (
    TERMINAL_JOB_STATUSES,
    ClaimedPlanningJob,
    JobEventPayload,
    PlanningQueueMessage,
    utc_now,
    validate_job_transition,
    validate_progress_transition,
)
from travel_planner.observability.context import CorrelationCarrier
from travel_planner.persistence.planning_models import (
    Plan,
    PlanningJob,
    PlanningJobEvent,
    PlanningJobEventType,
    PlanningJobStage,
    PlanningJobStatus,
    PlanStatus,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


async def get_owned_job(
    session: AsyncSession,
    *,
    job_id: UUID,
    owner_id: UUID,
    for_update: bool = False,
) -> PlanningJob | None:
    """Load a job only through its immutable requesting user."""
    statement = (
        select(PlanningJob)
        .join(PlanningJob.plan)
        .options(contains_eager(PlanningJob.plan))
        .where(PlanningJob.id == job_id, PlanningJob.requested_by == owner_id)
    )
    if for_update:
        statement = statement.with_for_update(of=(PlanningJob, Plan))
    return cast("PlanningJob | None", await session.scalar(statement))


async def get_job(
    session: AsyncSession, *, job_id: UUID, for_update: bool = False
) -> PlanningJob | None:
    """Load a worker-owned job without treating its correlation as authorization."""
    statement = (
        select(PlanningJob)
        .join(PlanningJob.plan)
        .options(contains_eager(PlanningJob.plan))
        .where(PlanningJob.id == job_id)
    )
    if for_update:
        statement = statement.with_for_update(of=(PlanningJob, Plan))
    return cast("PlanningJob | None", await session.scalar(statement))


async def append_event(
    session: AsyncSession,
    *,
    job: PlanningJob,
    event_type: PlanningJobEventType,
    payload: JobEventPayload | None = None,
) -> PlanningJobEvent:
    """Allocate a per-job sequence while the caller holds the job row lock."""
    event = PlanningJobEvent(
        job_id=job.id,
        sequence=job.next_event_sequence,
        event_type=event_type,
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        payload=(payload or JobEventPayload()).model_dump(mode="json", exclude_none=True),
    )
    job.next_event_sequence += 1
    session.add(event)
    await session.flush()
    return event


async def list_owned_events_after(
    session: AsyncSession,
    *,
    job_id: UUID,
    owner_id: UUID,
    after_sequence: int,
    limit: int = 100,
) -> tuple[PlanningJob | None, Sequence[PlanningJobEvent]]:
    """Read one bounded replay page without retaining a transaction."""
    job = await get_owned_job(session, job_id=job_id, owner_id=owner_id)
    if job is None:
        return None, ()
    events = (
        await session.scalars(
            select(PlanningJobEvent)
            .where(
                PlanningJobEvent.job_id == job_id,
                PlanningJobEvent.sequence > after_sequence,
            )
            .order_by(PlanningJobEvent.sequence)
            .limit(limit)
        )
    ).all()
    return job, events


async def get_latest_job_event(
    session: AsyncSession,
    *,
    job_id: UUID,
) -> PlanningJobEvent | None:
    """Return the newest persisted event for polling compensation."""
    return cast(
        "PlanningJobEvent | None",
        await session.scalar(
            select(PlanningJobEvent)
            .where(PlanningJobEvent.job_id == job_id)
            .order_by(PlanningJobEvent.sequence.desc())
            .limit(1)
        ),
    )


async def claim_next_job(
    session: AsyncSession,
    *,
    worker_id: str,
    lease_seconds: int = 60,
    now: datetime | None = None,
) -> ClaimedPlanningJob | None:
    """Claim queued or abandoned work with a database lease and SKIP LOCKED."""
    claimed_at = now or utc_now()
    statement = (
        select(PlanningJob)
        .join(PlanningJob.plan)
        .options(contains_eager(PlanningJob.plan))
        .where(
            or_(
                and_(
                    PlanningJob.status == PlanningJobStatus.QUEUED,
                    PlanningJob.available_at <= claimed_at,
                ),
                and_(
                    PlanningJob.status == PlanningJobStatus.RUNNING,
                    PlanningJob.lease_expires_at.is_not(None),
                    PlanningJob.lease_expires_at <= claimed_at,
                ),
            )
        )
        .order_by(PlanningJob.available_at, PlanningJob.created_at, PlanningJob.id)
        .with_for_update(skip_locked=True, of=(PlanningJob, Plan))
        .limit(1)
    )
    job = cast("PlanningJob | None", await session.scalar(statement))
    if job is None:
        return None

    if job.cancel_requested_at is not None:
        await mark_cancelled(session, job=job, now=claimed_at)
        return None
    if job.attempt_count >= job.max_attempts:
        await mark_failed(session, job=job, error_code="worker_lease_expired", now=claimed_at)
        return None

    if job.status is PlanningJobStatus.QUEUED:
        validate_job_transition(job.status, PlanningJobStatus.RUNNING)
    job.status = PlanningJobStatus.RUNNING
    job.plan.status = PlanStatus.GENERATING
    job.attempt_count += 1
    # Every claim restarts the non-resumable workflow from a clean stage. This
    # includes an expired lease reclaimed from an abandoned RUNNING attempt.
    job.stage = PlanningJobStage.QUEUED
    job.progress = 0
    job.worker_id = worker_id
    job.lease_expires_at = claimed_at + timedelta(seconds=lease_seconds)
    job.started_at = job.started_at or claimed_at
    job.finished_at = None
    job.error_code = None
    await append_event(
        session,
        job=job,
        event_type=PlanningJobEventType.STARTED,
        payload=JobEventPayload(attempt=job.attempt_count),
    )
    await session.flush()
    try:
        message = PlanningQueueMessage(
            job_id=job.id,
            correlation=CorrelationCarrier.model_validate(job.correlation),
        )
    except ValidationError:
        await mark_failed(
            session,
            job=job,
            error_code="invalid_correlation",
            now=claimed_at,
        )
        return None
    return ClaimedPlanningJob(
        id=job.id,
        plan_id=job.plan_id,
        requested_by=job.requested_by,
        type=job.type,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        worker_id=worker_id,
        message=message,
    )


async def checkpoint_job(
    session: AsyncSession,
    *,
    job_id: UUID,
    stage: PlanningJobStage,
    progress: int,
    worker_id: str,
    attempt_count: int,
    lease_seconds: int = 60,
    payload: JobEventPayload | None = None,
    now: datetime | None = None,
) -> bool | None:
    """Persist current-attempt progress; return None when its lease was fenced."""
    job = await get_job(session, job_id=job_id, for_update=True)
    if (
        job is None
        or job.status is not PlanningJobStatus.RUNNING
        or job.worker_id != worker_id
        or job.attempt_count != attempt_count
    ):
        return None
    validate_progress_transition(
        current_stage=job.stage,
        current_progress=job.progress,
        target_stage=stage,
        target_progress=progress,
    )
    stage_changed = stage is not job.stage
    job.stage = stage
    job.progress = progress
    job.lease_expires_at = (now or utc_now()) + timedelta(seconds=lease_seconds)
    await append_event(
        session,
        job=job,
        event_type=(
            PlanningJobEventType.STAGE_CHANGED if stage_changed else PlanningJobEventType.PROGRESS
        ),
        payload=payload,
    )
    await session.flush()
    return job.cancel_requested_at is not None


async def request_cancellation(
    session: AsyncSession,
    *,
    job: PlanningJob,
    now: datetime | None = None,
) -> PlanningJob:
    """Cancel queued work immediately or signal a running handler cooperatively."""
    requested_at = now or utc_now()
    if job.status in TERMINAL_JOB_STATUSES:
        raise ValueError("terminal jobs cannot be cancelled")
    if job.status is PlanningJobStatus.QUEUED:
        await mark_cancelled(session, job=job, now=requested_at)
    else:
        job.cancel_requested_at = job.cancel_requested_at or requested_at
        await session.flush()
    return job


async def mark_cancelled(
    session: AsyncSession,
    *,
    job: PlanningJob,
    now: datetime | None = None,
) -> None:
    """Move queued/running work to its terminal cancelled state."""
    validate_job_transition(job.status, PlanningJobStatus.CANCELLED)
    job.status = PlanningJobStatus.CANCELLED
    job.plan.status = PlanStatus.FAILED
    job.finished_at = now or utc_now()
    job.lease_expires_at = None
    job.worker_id = None
    job.error_code = "job_cancelled"
    await append_event(session, job=job, event_type=PlanningJobEventType.CANCELLED)
    await session.flush()


async def mark_needs_input(
    session: AsyncSession,
    *,
    job: PlanningJob,
    question_codes: tuple[str, ...],
    now: datetime | None = None,
) -> None:
    """Record a recognizable ambiguity using privacy-safe stable codes."""
    validate_job_transition(job.status, PlanningJobStatus.NEEDS_INPUT)
    job.status = PlanningJobStatus.NEEDS_INPUT
    job.plan.status = PlanStatus.NEEDS_INPUT
    job.finished_at = now or utc_now()
    job.lease_expires_at = None
    job.worker_id = None
    job.error_code = "planning_needs_input"
    await append_event(
        session,
        job=job,
        event_type=PlanningJobEventType.NEEDS_INPUT,
        payload=JobEventPayload(
            code="planning_needs_input",
            question_codes=question_codes,
        ),
    )
    await session.flush()


async def mark_succeeded(
    session: AsyncSession,
    *,
    job: PlanningJob,
    version_no: int,
    now: datetime | None = None,
) -> None:
    """Complete only after the publisher has installed a current version."""
    if job.plan.current_version_id is None:
        raise RuntimeError("a job cannot succeed before publishing a plan version")
    validate_job_transition(job.status, PlanningJobStatus.SUCCEEDED)
    job.status = PlanningJobStatus.SUCCEEDED
    job.stage = PlanningJobStage.COMPLETE
    job.progress = 100
    job.plan.status = PlanStatus.READY
    job.finished_at = now or utc_now()
    job.lease_expires_at = None
    job.worker_id = None
    job.error_code = None
    await append_event(
        session,
        job=job,
        event_type=PlanningJobEventType.COMPLETED,
        payload=JobEventPayload(version_no=version_no),
    )
    await session.flush()


async def schedule_retry(
    session: AsyncSession,
    *,
    job: PlanningJob,
    error_code: str,
    retry_after_seconds: int,
    now: datetime | None = None,
) -> bool:
    """Requeue within the fixed attempt bound, otherwise fail terminally."""
    failed_at = now or utc_now()
    if job.attempt_count >= job.max_attempts:
        await mark_failed(session, job=job, error_code=error_code, now=failed_at)
        return False
    validate_job_transition(job.status, PlanningJobStatus.QUEUED)
    job.status = PlanningJobStatus.QUEUED
    job.plan.status = PlanStatus.QUEUED
    job.stage = PlanningJobStage.QUEUED
    job.progress = 0
    job.available_at = failed_at + timedelta(seconds=retry_after_seconds)
    job.lease_expires_at = None
    job.worker_id = None
    job.error_code = error_code
    await append_event(
        session,
        job=job,
        event_type=PlanningJobEventType.RETRY_SCHEDULED,
        payload=JobEventPayload(
            code=error_code,
            retry_after_seconds=retry_after_seconds,
            attempt=job.attempt_count,
        ),
    )
    await session.flush()
    return True


async def mark_failed(
    session: AsyncSession,
    *,
    job: PlanningJob,
    error_code: str,
    now: datetime | None = None,
) -> None:
    """Record only a stable classification, never exception text."""
    if job.status is PlanningJobStatus.QUEUED:
        job.status = PlanningJobStatus.RUNNING
    validate_job_transition(job.status, PlanningJobStatus.FAILED)
    job.status = PlanningJobStatus.FAILED
    job.plan.status = PlanStatus.FAILED
    job.finished_at = now or utc_now()
    job.lease_expires_at = None
    job.worker_id = None
    job.error_code = error_code
    await append_event(
        session,
        job=job,
        event_type=PlanningJobEventType.FAILED,
        payload=JobEventPayload(code=error_code),
    )
    await session.flush()


__all__ = [
    "append_event",
    "checkpoint_job",
    "claim_next_job",
    "get_job",
    "get_owned_job",
    "list_owned_events_after",
    "mark_cancelled",
    "mark_failed",
    "mark_needs_input",
    "mark_succeeded",
    "request_cancellation",
    "schedule_retry",
]
