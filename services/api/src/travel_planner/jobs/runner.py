"""Short-transaction worker runner with lease fencing and duck-typed Agent injection."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from travel_planner.domains.plans.publication import (
    add_agent_run_audit,
    audit_from_value,
    draft_from_published_snapshot,
    publish_plan_version,
)
from travel_planner.jobs.errors import RetryableJobError, TerminalJobError
from travel_planner.jobs.repository import (
    checkpoint_job,
    claim_next_job,
    get_job,
    mark_cancelled,
    mark_failed,
    mark_needs_input,
    schedule_retry,
)
from travel_planner.observability.metrics import WorkerOperation
from travel_planner.observability.worker import run_observed_worker
from travel_planner.persistence.planning_models import (
    AgentRunStatus,
    PlanningJobStage,
    PlanningJobStatus,
    PlanningJobType,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from travel_planner.core.config import Settings
    from travel_planner.jobs.models import ClaimedPlanningJob
    from travel_planner.observability.runtime import ObservabilityState
    from travel_planner.persistence.database import Database

_RETRYABLE_FAILURE_CODES = frozenset(
    {
        "internal_error",
        "model_unavailable",
        "research_unavailable",
        "routing_unavailable",
    }
)
_STAGE_BY_NAME = {
    "requirements": PlanningJobStage.REQUIREMENTS,
    "research": PlanningJobStage.RESEARCH,
    "compose": PlanningJobStage.COMPOSE,
    "optimize": PlanningJobStage.OPTIMIZE,
    "budget": PlanningJobStage.BUDGET,
    "critique": PlanningJobStage.CRITIQUE,
    "repair": PlanningJobStage.CRITIQUE,
}


class PlanningRuntime(Protocol):
    """Resource-owning adapter injected by the Agent/provider composition root."""

    async def execute(
        self,
        job: ClaimedPlanningJob,
        *,
        progress_hook: Callable[[object], Awaitable[None]],
    ) -> object:
        """Load a detached trip snapshot, execute the Agent, and return its outcome."""
        ...


class JobCancellationRequested(asyncio.CancelledError):
    """Cooperative user cancellation, distinct from process/task shutdown."""


class StaleJobAttempt(asyncio.CancelledError):
    """Fence an abandoned worker after a later attempt owns the lease."""


@dataclass(slots=True)
class PlanningJobWorker:
    """Claim one durable job and settle it without an external-call transaction."""

    database: Database
    settings: Settings
    observability: ObservabilityState
    runtime: PlanningRuntime
    worker_id: str

    async def run_once(self) -> bool:
        """Process at most one job and return whether a claim was obtained."""
        async with self.database.transaction() as session:
            claimed = await claim_next_job(
                session,
                worker_id=self.worker_id,
                lease_seconds=self.settings.planning_job_lease_seconds,
            )
        if claimed is None:
            return False

        async def progress_hook(event: object) -> None:
            stage_name = _enum_value(_read(event, "stage"))
            progress = int(_read(event, "progress_percent"))
            stage = _STAGE_BY_NAME.get(stage_name)
            if stage is None:
                raise ValueError("Agent progress contained an unsupported stage")
            # Repair loops deliberately rerun optimization at 90%; keep the
            # durable stage monotonic while still emitting updated progress.
            if progress >= 90 and stage.value in {"optimize", "budget", "critique"}:
                stage = PlanningJobStage.CRITIQUE
            async with self.database.transaction() as session:
                cancelled = await checkpoint_job(
                    session,
                    job_id=claimed.id,
                    stage=stage,
                    progress=progress,
                    worker_id=claimed.worker_id,
                    attempt_count=claimed.attempt_count,
                    lease_seconds=self.settings.planning_job_lease_seconds,
                )
            if cancelled is None:
                raise StaleJobAttempt
            if cancelled:
                raise JobCancellationRequested

        operation = (
            WorkerOperation.PLAN_GENERATION
            if claimed.type is PlanningJobType.INITIAL_PLAN
            else WorkerOperation.PLAN_REPLANNING
        )
        try:
            outcome = await run_observed_worker(
                correlation=claimed.message.correlation,
                job_id=str(claimed.id),
                operation=operation,
                observability=self.observability,
                handler=lambda: self.runtime.execute(
                    claimed,
                    progress_hook=progress_hook,
                ),
            )
        except JobCancellationRequested:
            await self._cancel_current(claimed)
            return True
        except StaleJobAttempt:
            return True
        except RetryableJobError as error:
            await self._retry_current(
                claimed,
                code=error.code,
                retry_after_seconds=error.retry_after_seconds,
            )
            return True
        except TerminalJobError as error:
            await self._fail_current(claimed, code=error.code)
            return True
        except asyncio.CancelledError:
            # Process shutdown leaves the lease to expire; another attempt is
            # fenced from this task by worker_id + attempt_count.
            raise
        except Exception:
            await self._retry_current(
                claimed,
                code="worker_internal_error",
                retry_after_seconds=_retry_delay(claimed.attempt_count),
            )
            return True

        try:
            await self._settle_outcome(claimed, outcome)
        except asyncio.CancelledError:
            raise
        except Exception:
            await self._retry_current(
                claimed,
                code="worker_internal_error",
                retry_after_seconds=_retry_delay(claimed.attempt_count),
            )
        return True

    async def _settle_outcome(
        self,
        claimed: ClaimedPlanningJob,
        outcome: object,
    ) -> None:
        status = _enum_value(_read(outcome, "status"))
        if status == "published":
            async with self.database.transaction() as session:
                cancelled = await checkpoint_job(
                    session,
                    job_id=claimed.id,
                    stage=PlanningJobStage.PUBLISH,
                    progress=99,
                    worker_id=claimed.worker_id,
                    attempt_count=claimed.attempt_count,
                    lease_seconds=self.settings.planning_job_lease_seconds,
                )
            if cancelled is None:
                return
            if cancelled:
                await self._cancel_current(claimed)
                return
            draft = draft_from_published_snapshot(_read(outcome, "plan"))
            async with self.database.transaction() as session:
                await publish_plan_version(
                    session,
                    job_id=claimed.id,
                    draft=draft,
                    worker_id=claimed.worker_id,
                    attempt_count=claimed.attempt_count,
                )
            return

        audit = audit_from_value(_read(outcome, "audit"))
        async with self.database.transaction() as session:
            job = await get_job(session, job_id=claimed.id, for_update=True)
            if not _owns_attempt(job, claimed):
                return
            if job is None:  # pragma: no cover - narrowed by the ownership predicate
                return
            if job.cancel_requested_at is not None:
                await mark_cancelled(session, job=job)
                return
            if status == "needs_input":
                # The Agent's free-form questions may contain user or provider
                # text. Keep them process-local and persist only a stable code.
                if not _iter(_read(outcome, "questions")):
                    await mark_failed(
                        session,
                        job=job,
                        error_code="invalid_worker_outcome",
                    )
                    return
                add_agent_run_audit(
                    session,
                    job=job,
                    audit=audit,
                    status=AgentRunStatus.SUCCEEDED,
                )
                await session.flush()
                await mark_needs_input(
                    session,
                    job=job,
                    question_codes=("confirm_destination",),
                )
                return
            if status != "failed":
                await mark_failed(session, job=job, error_code="invalid_worker_outcome")
                return
            failure_code = _enum_value(_read(outcome, "failure_code"))
            add_agent_run_audit(
                session,
                job=job,
                audit=audit,
                status=AgentRunStatus.FAILED,
            )
            await session.flush()
            if failure_code in _RETRYABLE_FAILURE_CODES:
                await schedule_retry(
                    session,
                    job=job,
                    error_code=failure_code,
                    retry_after_seconds=_retry_delay(claimed.attempt_count),
                )
            else:
                await mark_failed(session, job=job, error_code=failure_code)

    async def _cancel_current(self, claimed: ClaimedPlanningJob) -> None:
        async with self.database.transaction() as session:
            job = await get_job(session, job_id=claimed.id, for_update=True)
            if not _owns_attempt(job, claimed) or job is None:
                return
            await mark_cancelled(session, job=job)

    async def _retry_current(
        self,
        claimed: ClaimedPlanningJob,
        *,
        code: str,
        retry_after_seconds: int,
    ) -> None:
        async with self.database.transaction() as session:
            job = await get_job(session, job_id=claimed.id, for_update=True)
            if not _owns_attempt(job, claimed):
                return
            if job is None:  # pragma: no cover - narrowed by the ownership predicate
                return
            if job.cancel_requested_at is not None:
                await mark_cancelled(session, job=job)
                return
            await schedule_retry(
                session,
                job=job,
                error_code=code,
                retry_after_seconds=retry_after_seconds,
            )

    async def _fail_current(
        self,
        claimed: ClaimedPlanningJob,
        *,
        code: str,
    ) -> None:
        async with self.database.transaction() as session:
            job = await get_job(session, job_id=claimed.id, for_update=True)
            if not _owns_attempt(job, claimed):
                return
            if job is None:  # pragma: no cover - narrowed by the ownership predicate
                return
            if job.cancel_requested_at is not None:
                await mark_cancelled(session, job=job)
                return
            await mark_failed(session, job=job, error_code=code)


def _owns_attempt(job: Any | None, claimed: ClaimedPlanningJob) -> bool:
    return bool(
        job is not None
        and job.status is PlanningJobStatus.RUNNING
        and job.worker_id == claimed.worker_id
        and job.attempt_count == claimed.attempt_count
    )


def _retry_delay(attempt_count: int) -> int:
    delay: int = 1 << attempt_count
    return min(60, max(1, delay))


def _read(value: object, name: str) -> Any:
    if isinstance(value, dict):
        if name not in value:
            raise ValueError(f"worker outcome omitted {name}")
        return value[name]
    try:
        return getattr(value, name)
    except AttributeError:
        raise ValueError(f"worker outcome omitted {name}") from None


def _iter(value: object) -> tuple[object, ...]:
    if isinstance(value, (str, bytes, dict)):
        raise ValueError("worker outcome collection has an invalid shape")
    try:
        return tuple(value)  # type: ignore[arg-type]
    except TypeError:
        raise ValueError("worker outcome collection has an invalid shape") from None


def _enum_value(value: object) -> str:
    raw = getattr(value, "value", value)
    if not isinstance(raw, str):
        raise ValueError("worker outcome enum has an invalid shape")
    return raw


__all__ = [
    "JobCancellationRequested",
    "PlanningJobWorker",
    "PlanningRuntime",
    "StaleJobAttempt",
]
