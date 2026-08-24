"""Tests for the allowlisted JSON log contract."""

import io
import json
import logging

from opentelemetry.sdk.trace import TracerProvider

from travel_planner.core.config import Settings
from travel_planner.observability.context import LogContext, bind_log_context
from travel_planner.observability.logging import configure_logging


def test_json_logging_contains_correlation_and_omits_exception_text() -> None:
    """Logs are parseable, correlated, and do not serialize exception payloads."""
    output = io.StringIO()
    settings = Settings(environment="test")
    provider = TracerProvider()
    tracer = provider.get_tracer("test")
    logger = logging.getLogger("travel_planner.tests.logging")

    try:
        configure_logging(settings, stream=output)
        logging.getLogger("httpx2").info(
            "GET https://provider.example/search?token=never-log-this-query-secret"
        )
        with (
            tracer.start_as_current_span("test-span"),
            bind_log_context(
                LogContext(request_id="request-123", component="worker", job_id="job-123")
            ),
        ):
            try:
                raise RuntimeError("never-log-this-provider-secret")
            except RuntimeError:
                logger.exception(
                    "Safe failure summary",
                    extra={"error_type": "RuntimeError", "event": "test.failed"},
                )

        payload = json.loads(output.getvalue())

        assert payload["timestamp"].endswith("Z")
        assert payload["level"] == "error"
        assert payload["event"] == "test.failed"
        assert payload["service"] == "travel-planner-api"
        assert payload["environment"] == "test"
        assert payload["component"] == "worker"
        assert payload["request_id"] == "request-123"
        assert payload["job_id"] == "job-123"
        assert len(payload["trace_id"]) == 32
        assert len(payload["span_id"]) == 16
        assert "never-log-this-provider-secret" not in output.getvalue()
        assert "never-log-this-query-secret" not in output.getvalue()
    finally:
        provider.shutdown()
        configure_logging(settings)


def test_reconfiguring_logging_keeps_one_owned_handler() -> None:
    """Repeated application factory calls cannot duplicate JSON log lines."""
    settings = Settings(environment="test")
    first_output = io.StringIO()
    second_output = io.StringIO()

    try:
        configure_logging(settings, stream=first_output)
        configure_logging(settings, stream=second_output)
        logging.getLogger("travel_planner.tests.logging").info(
            "One line",
            extra={"event": "test.once"},
        )

        owned_handlers = [
            handler
            for handler in logging.getLogger().handlers
            if handler.get_name() == "travel_planner_json"
        ]
        assert len(owned_handlers) == 1
        assert first_output.getvalue() == ""
        assert len(second_output.getvalue().splitlines()) == 1
    finally:
        configure_logging(settings)


def test_uvicorn_messages_cannot_bypass_exception_sanitization() -> None:
    """Lifespan tracebacks in a Uvicorn message are replaced with a fixed value."""
    output = io.StringIO()
    settings = Settings(environment="test")

    try:
        configure_logging(settings, stream=output)
        logging.getLogger("uvicorn.error").error(
            "Application startup failed: never-log-this-lifespan-secret"
        )

        payload = json.loads(output.getvalue())

        assert payload["message"] == "Uvicorn process event"
        assert "never-log-this-lifespan-secret" not in output.getvalue()
    finally:
        configure_logging(settings)
