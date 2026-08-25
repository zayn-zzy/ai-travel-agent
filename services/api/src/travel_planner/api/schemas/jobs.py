"""Public polling and resumable event representations for planning jobs."""

# ruff: noqa: TC001 -- Pydantic resolves enum annotations at runtime.

from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves at runtime
from typing import Annotated
from uuid import UUID  # noqa: TC003 - Pydantic resolves at runtime

from pydantic import BaseModel, ConfigDict, Field

from travel_planner.persistence.planning_models import (
    PlanningJobEventType,
    PlanningJobStage,
    PlanningJobStatus,
    PlanningJobType,
)


class JobSchema(BaseModel):
    """Strict API schema base."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class JobEventData(JobSchema):
    """Sanitized and bounded optional event information."""

    code: str | None = None
    version_no: int | None = None
    retry_after_seconds: int | None = None
    attempt: int | None = None
    warning_codes: tuple[str, ...] = ()
    question_codes: tuple[str, ...] = ()


class JobEventResponse(JobSchema):
    """One persisted event; ``id`` is monotonic within its job."""

    id: Annotated[int, Field(ge=1)]
    type: PlanningJobEventType
    status: PlanningJobStatus
    stage: PlanningJobStage
    progress: Annotated[int, Field(ge=0, le=100)]
    created_at: datetime
    payload: JobEventData


class JobResponse(JobSchema):
    """Polling compensation for clients that cannot maintain SSE."""

    id: UUID
    plan_id: UUID
    type: PlanningJobType
    status: PlanningJobStatus
    stage: PlanningJobStage
    progress: Annotated[int, Field(ge=0, le=100)]
    attempt_count: Annotated[int, Field(ge=0)]
    max_attempts: Annotated[int, Field(ge=1)]
    cancel_requested: bool
    error_code: str | None
    latest_event_id: int | None
    latest_event: JobEventResponse | None
    question_codes: tuple[str, ...] = ()
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


__all__ = ["JobEventData", "JobEventResponse", "JobResponse"]
