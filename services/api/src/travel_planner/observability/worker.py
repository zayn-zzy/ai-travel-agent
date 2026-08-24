"""Transport-neutral worker execution boundary with trace continuation."""

from __future__ import annotations

import logging
from time import perf_counter
from typing import TYPE_CHECKING, TypeVar

from opentelemetry.trace import SpanKind, Status, StatusCode

from travel_planner.observability.context import (
    CorrelationCarrier,
    LogContext,
    bind_log_context,
    extract_parent_context,
    validate_context_value,
)
from travel_planner.observability.metrics import (
    ErrorComponent,
    ErrorKind,
    WorkerOperation,
    WorkerOutcome,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from travel_planner.observability.runtime import ObservabilityState

logger = logging.getLogger(__name__)

ResultT = TypeVar("ResultT")


async def run_observed_worker(
    *,
    correlation: CorrelationCarrier,
    job_id: str,
    operation: WorkerOperation,
    observability: ObservabilityState,
    handler: Callable[[], Awaitable[ResultT]],
) -> ResultT:
    """Run one handler in a consumer span derived only from serialized metadata."""
    if not isinstance(operation, WorkerOperation):
        raise TypeError("operation must be a code-owned WorkerOperation")
    safe_job_id = validate_context_value(job_id, field_name="job_id")
    safe_operation = operation.value
    parent_context, parent_span_id = extract_parent_context(correlation)

    started_at = perf_counter()
    with (
        observability.tracer.start_as_current_span(
            safe_operation,
            context=parent_context,
            kind=SpanKind.CONSUMER,
            record_exception=False,
            set_status_on_exception=False,
        ) as span,
        bind_log_context(
            LogContext(
                request_id=correlation.request_id,
                component="worker",
                job_id=safe_job_id,
                parent_span_id=parent_span_id,
            )
        ),
    ):
        logger.info(
            "Worker execution started",
            extra={"event": "worker.execution.started", "operation": safe_operation},
        )
        try:
            result = await handler()
        except Exception as error:
            duration_seconds = perf_counter() - started_at
            span.set_status(Status(StatusCode.ERROR, type(error).__name__))
            observability.metrics.record_error(
                component=ErrorComponent.WORKER,
                kind=ErrorKind.UNHANDLED,
            )
            observability.metrics.record_worker_execution(
                operation=operation,
                outcome=WorkerOutcome.FAILURE,
                duration_seconds=duration_seconds,
            )
            logger.error(
                "Worker execution failed",
                extra={
                    "duration_seconds": duration_seconds,
                    "error_type": type(error).__name__,
                    "event": "worker.execution.failed",
                    "operation": safe_operation,
                    "outcome": "failure",
                },
            )
            raise

        duration_seconds = perf_counter() - started_at
        observability.metrics.record_worker_execution(
            operation=operation,
            outcome=WorkerOutcome.SUCCESS,
            duration_seconds=duration_seconds,
        )
        logger.info(
            "Worker execution completed",
            extra={
                "duration_seconds": duration_seconds,
                "event": "worker.execution.completed",
                "operation": safe_operation,
                "outcome": "success",
            },
        )
        return result
