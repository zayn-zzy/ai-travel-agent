"""Planning job polling, cancellation, and resumable SSE endpoints."""

# ruff: noqa: TC001 -- FastAPI resolves dependency annotations at runtime.

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Annotated
from uuid import UUID  # noqa: TC003 - FastAPI resolves at runtime

import anyio
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from travel_planner.api.dependencies.database import (
    DatabaseSession,
    get_database,
)
from travel_planner.api.dependencies.users import CurrentUserDependency
from travel_planner.api.schemas.jobs import JobResponse
from travel_planner.core.config import Settings
from travel_planner.jobs.errors import JobEventCursorError, JobNotFoundError
from travel_planner.jobs.models import TERMINAL_JOB_STATUSES
from travel_planner.jobs.repository import get_owned_job, list_owned_events_after
from travel_planner.jobs.service import cancel_job, event_to_response, get_job_response
from travel_planner.persistence.database import Database

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

router = APIRouter(prefix="/jobs", tags=["planning-jobs"])


@router.get(
    "/{job_id}",
    operation_id="get_planning_job",
    response_model=JobResponse,
    summary="Poll a planning job",
)
async def get_job_route(
    job_id: UUID,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> JobResponse:
    """Return state plus the newest event for refresh recovery."""
    return await get_job_response(session, owner=current_user, job_id=job_id)


@router.post(
    "/{job_id}/cancel",
    operation_id="cancel_planning_job",
    response_model=JobResponse,
    summary="Cancel a planning job",
)
async def cancel_job_route(
    job_id: UUID,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> JobResponse:
    """Cancel queued work or request cooperative running cancellation."""
    return await cancel_job(session, owner=current_user, job_id=job_id)


@router.get(
    "/{job_id}/events",
    operation_id="stream_planning_job_events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "A resumable server-sent event stream.",
            "content": {"text/event-stream": {}},
        }
    },
    summary="Stream planning job progress",
)
async def stream_job_events_route(
    job_id: UUID,
    request: Request,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
    database: Annotated[Database, Depends(get_database)],
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Replay persisted events then poll in short independent transactions."""
    cursor = _parse_last_event_id(last_event_id)
    job = await get_owned_job(session, job_id=job_id, owner_id=current_user.id)
    if job is None:
        raise JobNotFoundError
    if cursor >= job.next_event_sequence:
        raise JobEventCursorError
    owner_id = current_user.id
    settings = request.app.state.settings
    if not isinstance(settings, Settings):
        raise RuntimeError("Application settings are not configured")
    return StreamingResponse(
        _event_stream(
            database=database,
            owner_id=owner_id,
            job_id=job_id,
            after_sequence=cursor,
            poll_seconds=settings.planning_sse_poll_seconds,
            heartbeat_seconds=settings.planning_sse_heartbeat_seconds,
            max_connection_seconds=settings.planning_sse_max_connection_seconds,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


async def _event_stream(
    *,
    database: Database,
    owner_id: UUID,
    job_id: UUID,
    after_sequence: int,
    poll_seconds: float,
    heartbeat_seconds: float,
    max_connection_seconds: float,
) -> AsyncIterator[str]:
    cursor = after_sequence
    started_at = time.monotonic()
    last_emitted_at = started_at
    while True:
        now = time.monotonic()
        if now - started_at >= max_connection_seconds:
            return
        async with database.transaction() as session:
            job, events = await list_owned_events_after(
                session,
                job_id=job_id,
                owner_id=owner_id,
                after_sequence=cursor,
                limit=100,
            )
            if job is None:
                return
            terminal = job.status in TERMINAL_JOB_STATUSES
            serialized = [event_to_response(event) for event in events]
        if serialized:
            for event in serialized:
                cursor = event.id
                last_emitted_at = time.monotonic()
                yield (
                    f"id: {event.id}\n"
                    f"event: {event.type.value}\n"
                    f"data: {json.dumps(event.model_dump(mode='json'), separators=(',', ':'))}\n\n"
                )
            continue
        if terminal:
            return
        now = time.monotonic()
        if now - last_emitted_at >= heartbeat_seconds:
            last_emitted_at = now
            yield ": keep-alive\n\n"
        remaining = max_connection_seconds - (now - started_at)
        await anyio.sleep(min(poll_seconds, max(0.0, remaining)))


def _parse_last_event_id(value: str | None) -> int:
    if value is None:
        return 0
    if not 1 <= len(value) <= 19 or not value.isascii() or not value.isdecimal():
        raise JobEventCursorError
    cursor = int(value)
    if cursor > 9_223_372_036_854_775_807:
        raise JobEventCursorError
    return cursor


__all__ = ["router"]
