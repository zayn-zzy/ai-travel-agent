"""Strict queue messages, state transitions, and worker-facing job values."""

# ruff: noqa: TC001, TC003 -- Pydantic resolves queue annotations at runtime.

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from travel_planner.observability.context import CorrelationCarrier
from travel_planner.persistence.planning_models import (
    PlanningJobStage,
    PlanningJobStatus,
    PlanningJobType,
)

TERMINAL_JOB_STATUSES = frozenset(
    {
        PlanningJobStatus.NEEDS_INPUT,
        PlanningJobStatus.SUCCEEDED,
        PlanningJobStatus.FAILED,
        PlanningJobStatus.CANCELLED,
    }
)
_STAGE_ORDER = {stage: index for index, stage in enumerate(PlanningJobStage)}
_TRANSITIONS = {
    PlanningJobStatus.QUEUED: frozenset({PlanningJobStatus.RUNNING, PlanningJobStatus.CANCELLED}),
    PlanningJobStatus.RUNNING: frozenset(
        {
            PlanningJobStatus.QUEUED,
            PlanningJobStatus.NEEDS_INPUT,
            PlanningJobStatus.SUCCEEDED,
            PlanningJobStatus.FAILED,
            PlanningJobStatus.CANCELLED,
        }
    ),
    PlanningJobStatus.NEEDS_INPUT: frozenset(),
    PlanningJobStatus.SUCCEEDED: frozenset(),
    PlanningJobStatus.FAILED: frozenset({PlanningJobStatus.QUEUED}),
    PlanningJobStatus.CANCELLED: frozenset(),
}
_EVENT_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class JobValue(BaseModel):
    """Strict immutable base for values crossing the queue boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class PlanningQueueMessage(JobValue):
    """Minimal at-least-once work message; requirements stay in PostgreSQL."""

    schema_version: Literal[1] = 1
    job_id: UUID
    correlation: CorrelationCarrier


class JobEventPayload(JobValue):
    """Bounded codes permitted in persisted and user-visible progress events.

    Event rows are durable replay state, so they must never contain model text,
    user-authored requirements, or provider display content.
    """

    code: str | None = None
    version_no: Annotated[int | None, Field(ge=1)] = None
    retry_after_seconds: Annotated[int | None, Field(ge=1, le=3600)] = None
    attempt: Annotated[int | None, Field(ge=1, le=10)] = None
    warning_codes: Annotated[tuple[str, ...], Field(max_length=20)] = ()
    question_codes: Annotated[tuple[str, ...], Field(max_length=10)] = ()

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str | None) -> str | None:
        if value is not None and _EVENT_CODE_PATTERN.fullmatch(value) is None:
            raise ValueError("event code must be stable snake_case")
        return value

    @field_validator("warning_codes", "question_codes")
    @classmethod
    def validate_stable_codes(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(values)) != len(values):
            raise ValueError("event codes must be unique")
        if any(_EVENT_CODE_PATTERN.fullmatch(value) is None for value in values):
            raise ValueError("event codes must use stable snake_case")
        return values


@dataclass(frozen=True, slots=True)
class ClaimedPlanningJob:
    """Detached work description safe to use without an open transaction."""

    id: UUID
    plan_id: UUID
    requested_by: UUID
    type: PlanningJobType
    attempt_count: int
    max_attempts: int
    worker_id: str
    message: PlanningQueueMessage


def validate_job_transition(
    current: PlanningJobStatus,
    target: PlanningJobStatus,
) -> None:
    """Reject impossible lifecycle changes before writing them."""
    if target not in _TRANSITIONS[current]:
        raise ValueError(f"job cannot transition from {current.value} to {target.value}")


def validate_progress_transition(
    *,
    current_stage: PlanningJobStage,
    current_progress: int,
    target_stage: PlanningJobStage,
    target_progress: int,
) -> None:
    """Require monotonic stage/progress updates within a running attempt."""
    if not 0 <= target_progress <= 100:
        raise ValueError("job progress must be between zero and one hundred")
    if _STAGE_ORDER[target_stage] < _STAGE_ORDER[current_stage]:
        raise ValueError("job stages cannot move backwards")
    if target_progress < current_progress:
        raise ValueError("job progress cannot move backwards")


def trace_id_from_correlation(correlation: CorrelationCarrier) -> str:
    """Extract the already-validated W3C trace identifier."""
    return correlation.traceparent.split("-", maxsplit=3)[1]


def utc_now() -> datetime:
    """Importable UTC clock used as a deterministic patch point in tests."""
    from datetime import timezone

    return datetime.now(timezone.utc)


__all__ = [
    "TERMINAL_JOB_STATUSES",
    "ClaimedPlanningJob",
    "JobEventPayload",
    "PlanningQueueMessage",
    "trace_id_from_correlation",
    "utc_now",
    "validate_job_transition",
    "validate_progress_transition",
]
