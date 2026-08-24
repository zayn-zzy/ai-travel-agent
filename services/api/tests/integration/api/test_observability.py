"""Integration tests for HTTP observability and API-to-worker correlation."""

import asyncio
import io
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from travel_planner.core.config import Settings
from travel_planner.main import create_app
from travel_planner.observability.context import (
    CorrelationCarrier,
    capture_correlation,
    get_log_context,
    get_trace_identifiers,
)
from travel_planner.observability.logging import configure_logging
from travel_planner.observability.metrics import WorkerOperation
from travel_planner.observability.runtime import ObservabilityState, create_observability
from travel_planner.observability.worker import run_observed_worker

INCOMING_TRACEPARENT = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def test_http_response_propagates_safe_request_and_trace_headers() -> None:
    """The API participates in W3C tracing and returns its correlation IDs."""
    settings = Settings(environment="test")
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            response = client.get(
                "/health/live",
                headers={
                    "traceparent": INCOMING_TRACEPARENT,
                    "x-request-id": "request-123",
                },
            )
            regenerated = client.get(
                "/health/live",
                headers={"x-request-id": "unsafe request id"},
            )

        assert response.status_code == 200
        assert response.headers["x-request-id"] == "request-123"
        assert response.headers["x-trace-id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
        assert response.headers["traceparent"].startswith("00-4bf92f3577b34da6a3ce929d0e0e4736-")
        assert response.headers["traceparent"] != INCOMING_TRACEPARENT
        assert regenerated.headers["x-request-id"] != "unsafe request id"
        assert len(regenerated.headers["x-request-id"]) == 32
    finally:
        _observability(app).tracer_provider.shutdown()


def test_metrics_use_templates_and_exclude_the_scrape_endpoint() -> None:
    """Prometheus labels never contain concrete paths or correlation IDs."""
    settings = Settings(environment="test")
    app = create_app(settings)

    @app.get("/_test/items/{item_id}")
    async def get_item(item_id: str) -> dict[str, str]:
        return {"item_id": item_id}

    try:
        with TestClient(app) as client:
            response = client.get(
                "/_test/items/concrete-item-123",
                headers={"x-request-id": "request-metrics-123"},
            )
            client.get("/missing/first-value")
            client.get("/missing/second-value")
            client.request("ATTACKER-METHOD-1", "/missing/method-value")
            metrics_response = client.get("/metrics")
            second_metrics_response = client.get("/metrics")

        assert response.status_code == 200
        assert metrics_response.status_code == 200
        assert metrics_response.headers["content-type"].startswith("text/plain")
        assert metrics_response.headers["cache-control"] == "no-store"
        assert "x-trace-id" in metrics_response.headers
        metrics = second_metrics_response.text
        assert 'route="/_test/items/{item_id}"' in metrics
        assert 'route="unmatched",status_class="4xx"} 2.0' in metrics
        assert (
            'travel_planner_http_requests_total{method="OTHER",route="unmatched",'
            'status_class="4xx"} 1.0'
        ) in metrics
        assert "concrete-item-123" not in metrics
        assert "request-metrics-123" not in metrics
        assert 'route="/metrics"' not in metrics
        assert "/metrics" not in app.openapi()["paths"]
    finally:
        _observability(app).tracer_provider.shutdown()


def test_serialized_request_context_links_api_and_worker() -> None:
    """One request remains correlated after a JSON queue boundary and context reset."""
    settings = Settings(environment="test")
    api_exporter = InMemorySpanExporter()
    worker_exporter = InMemorySpanExporter()
    app = create_app(settings, span_exporter=api_exporter)
    api_observability = _observability(app)
    worker_observability: ObservabilityState | None = None
    output = io.StringIO()

    @app.get("/_test/correlation")
    async def capture_api_context() -> dict[str, object]:
        _, span_id = get_trace_identifiers()
        return {
            "api_span_id": span_id,
            "carrier": capture_correlation().model_dump(mode="json", exclude_none=True),
        }

    try:
        configure_logging(settings, stream=output)
        with TestClient(app) as client:
            response = client.get(
                "/_test/correlation",
                headers={
                    "traceparent": INCOMING_TRACEPARENT,
                    "x-request-id": "request-across-boundaries",
                },
            )

        response_body = response.json()
        serialized = json.dumps(response_body["carrier"])
        correlation = CorrelationCarrier.model_validate_json(serialized)
        assert get_log_context() is None

        worker_settings = Settings(
            environment="test",
            service_name="travel-planner-worker",
        )
        worker_observability = create_observability(
            worker_settings,
            span_exporter=worker_exporter,
        )
        configure_logging(worker_settings, stream=output)

        async def worker_handler() -> dict[str, str | None]:
            context = get_log_context()
            trace_id, span_id = get_trace_identifiers()
            return {
                "request_id": context.request_id if context is not None else None,
                "trace_id": trace_id,
                "span_id": span_id,
            }

        worker_result = asyncio.run(
            run_observed_worker(
                correlation=correlation,
                job_id="job-correlation-probe",
                operation=WorkerOperation.PLAN_GENERATION,
                observability=worker_observability,
                handler=worker_handler,
            )
        )

        records = [json.loads(line) for line in output.getvalue().splitlines()]
        api_log = next(record for record in records if record["event"] == "http.request.completed")
        worker_log = next(
            record for record in records if record["event"] == "worker.execution.completed"
        )

        assert response.status_code == 200
        assert api_log["request_id"] == worker_log["request_id"]
        assert api_log["trace_id"] == worker_log["trace_id"]
        assert api_log["span_id"] != worker_log["span_id"]
        assert worker_log["parent_span_id"] == api_log["span_id"]
        assert api_log["service"] == "travel-planner-api"
        assert worker_log["service"] == "travel-planner-worker"
        assert worker_result == {
            "request_id": "request-across-boundaries",
            "trace_id": api_log["trace_id"],
            "span_id": worker_log["span_id"],
        }
        assert get_log_context() is None

        worker_span = next(
            span
            for span in worker_exporter.get_finished_spans()
            if span.name == "planning.generate"
        )
        api_span = next(
            span
            for span in api_exporter.get_finished_spans()
            if span.name == "GET /_test/correlation"
        )
        assert api_span.kind is SpanKind.SERVER
        assert api_span.resource.attributes["service.name"] == "travel-planner-api"
        assert worker_span.kind is SpanKind.CONSUMER
        assert worker_span.resource.attributes["service.name"] == "travel-planner-worker"
        assert worker_span.parent is not None
        assert f"{worker_span.parent.span_id:016x}" == response_body["api_span_id"]
    finally:
        api_observability.tracer_provider.shutdown()
        if worker_observability is not None:
            worker_observability.tracer_provider.shutdown()
        configure_logging(settings)


def test_http_server_span_uses_a_privacy_allowlist() -> None:
    """Exporter data omits query, client, header, and exception secrets."""
    settings = Settings(environment="test")
    exporter = InMemorySpanExporter()
    app = create_app(settings, span_exporter=exporter)

    @app.get("/_test/private-span")
    async def private_span() -> None:
        raise RuntimeError("exception-secret-value")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/_test/private-span?special_requirements=query-secret-value",
            headers={
                "Authorization": "Bearer authorization-secret-value",
                "Cookie": "session=cookie-secret-value",
                "traceparent": INCOMING_TRACEPARENT,
                "tracestate": "vendor=tracestate-secret-value",
                "User-Agent": "user-agent-secret-value",
            },
        )

    spans = exporter.get_finished_spans()
    server_span = next(span for span in spans if span.kind is SpanKind.SERVER)
    exported = repr(
        (
            server_span.attributes,
            server_span.context.trace_state,
            server_span.events,
        )
    )

    assert response.status_code == 500
    assert server_span.name == "GET /_test/private-span"
    assert dict(server_span.attributes or {}) == {
        "http.request.method": "GET",
        "http.response.status_code": 500,
        "http.route": "/_test/private-span",
    }
    assert "query-secret-value" not in exported
    assert "authorization-secret-value" not in exported
    assert "cookie-secret-value" not in exported
    assert "user-agent-secret-value" not in exported
    assert "tracestate-secret-value" not in exported
    assert "exception-secret-value" not in exported


def _observability(app: FastAPI) -> ObservabilityState:
    state = getattr(app.state, "observability", None)
    assert isinstance(state, ObservabilityState)
    return state
