"""Tests for worker trace continuation and cleanup."""

import asyncio
import io
import json
from typing import cast

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from travel_planner.core.config import Settings
from travel_planner.observability.context import (
    CorrelationCarrier,
    LogContext,
    bind_log_context,
    capture_correlation,
    get_log_context,
    get_trace_identifiers,
)
from travel_planner.observability.logging import configure_logging
from travel_planner.observability.metrics import WorkerOperation
from travel_planner.observability.runtime import create_observability
from travel_planner.observability.worker import run_observed_worker


def test_worker_continues_serialized_api_trace_with_a_child_span() -> None:
    """A JSON carrier, rather than process context, links API and worker logs."""
    settings = Settings(environment="test")
    exporter = InMemorySpanExporter()
    observability = create_observability(settings, span_exporter=exporter)
    output = io.StringIO()

    try:
        configure_logging(settings, stream=output)
        with (
            observability.tracer.start_as_current_span("api.request"),
            bind_log_context(LogContext(request_id="request-123", component="api")),
        ):
            api_trace_id, api_span_id = get_trace_identifiers()
            captured = capture_correlation()

        correlation = CorrelationCarrier.model_validate_json(captured.model_dump_json())
        assert get_log_context() is None

        async def handler() -> tuple[str | None, str | None]:
            return get_trace_identifiers()

        worker_trace_id, worker_span_id = asyncio.run(
            run_observed_worker(
                correlation=correlation,
                job_id="job-123",
                operation=WorkerOperation.PLAN_GENERATION,
                observability=observability,
                handler=handler,
            )
        )

        assert worker_trace_id == api_trace_id
        assert worker_span_id != api_span_id
        assert get_log_context() is None

        worker_log = next(
            json.loads(line)
            for line in output.getvalue().splitlines()
            if json.loads(line)["event"] == "worker.execution.completed"
        )
        assert worker_log["request_id"] == "request-123"
        assert worker_log["trace_id"] == api_trace_id
        assert worker_log["span_id"] == worker_span_id
        assert worker_log["parent_span_id"] == api_span_id

        worker_span = next(
            span for span in exporter.get_finished_spans() if span.name == "planning.generate"
        )
        assert worker_span.parent is not None
        assert f"{worker_span.parent.span_id:016x}" == api_span_id
    finally:
        observability.tracer_provider.shutdown()
        configure_logging(settings)


def test_worker_failure_is_counted_without_logging_exception_text() -> None:
    """Worker errors preserve correlation but omit sensitive exception messages."""
    settings = Settings(environment="test")
    observability = create_observability(settings)
    output = io.StringIO()

    try:
        configure_logging(settings, stream=output)
        with (
            observability.tracer.start_as_current_span("api.request"),
            bind_log_context(LogContext(request_id="request-456", component="api")),
        ):
            correlation = capture_correlation()

        async def failed_handler() -> None:
            raise RuntimeError("never-log-this-worker-secret")

        with pytest.raises(RuntimeError, match="never-log-this-worker-secret"):
            asyncio.run(
                run_observed_worker(
                    correlation=correlation,
                    job_id="job-456",
                    operation=WorkerOperation.PLAN_GENERATION,
                    observability=observability,
                    handler=failed_handler,
                )
            )

        assert "never-log-this-worker-secret" not in output.getvalue()
        failure_log = next(
            json.loads(line)
            for line in output.getvalue().splitlines()
            if json.loads(line)["event"] == "worker.execution.failed"
        )
        assert failure_log["request_id"] == "request-456"
        assert failure_log["error_type"] == "RuntimeError"
        metrics = observability.metrics
        failure_sample = metrics.worker_executions_total.labels(
            operation=WorkerOperation.PLAN_GENERATION.value,
            outcome="failure",
        )
        assert failure_sample._value.get() == 1.0
        failure_duration = metrics.worker_execution_duration_seconds.labels(
            operation=WorkerOperation.PLAN_GENERATION.value,
            outcome="failure",
        )
        assert failure_duration._sum.get() >= 0.0
        assert get_log_context() is None
    finally:
        observability.tracer_provider.shutdown()
        configure_logging(settings)


def test_worker_rejects_unregistered_operation_before_creating_metrics() -> None:
    """Arbitrary operation strings cannot create unbounded spans or series."""
    settings = Settings(environment="test")
    observability = create_observability(settings)
    try:
        with (
            observability.tracer.start_as_current_span("api.request"),
            bind_log_context(LogContext(request_id="request-789", component="api")),
        ):
            correlation = capture_correlation()

        async def handler() -> None:
            return None

        unregistered = cast("WorkerOperation", "planning.user-controlled-value")
        with pytest.raises(TypeError, match="code-owned WorkerOperation"):
            asyncio.run(
                run_observed_worker(
                    correlation=correlation,
                    job_id="job-789",
                    operation=unregistered,
                    observability=observability,
                    handler=handler,
                )
            )
    finally:
        observability.tracer_provider.shutdown()
