"""Tests for bounded, application-scoped Prometheus collectors."""

from prometheus_client import CollectorRegistry, generate_latest

from travel_planner.observability.metrics import (
    ObservabilityMetrics,
    WorkerOperation,
    WorkerOutcome,
)
from travel_planner.providers.contracts import ProviderService
from travel_planner.providers.telemetry import (
    ProviderCacheOutcome,
    ProviderCallOutcome,
    ProviderOperation,
    ProviderRateLimitOutcome,
)


def test_http_metrics_use_route_templates_and_status_classes() -> None:
    """HTTP series contain bounded labels and no per-request identifiers."""
    registry = CollectorRegistry()
    metrics = ObservabilityMetrics(registry)

    metrics.start_http_request("GET")
    metrics.finish_http_request(
        method="GET",
        route="/api/v1/trips/{trip_id}",
        status_code=200,
        duration_seconds=0.125,
    )
    payload = generate_latest(registry).decode()

    assert (
        'travel_planner_http_requests_total{method="GET",route="/api/v1/trips/{trip_id}",'
        'status_class="2xx"} 1.0'
    ) in payload
    assert 'travel_planner_http_requests_in_progress{method="GET"} 0.0' in payload
    assert "travel_planner_http_request_duration_seconds_count" in payload
    assert "request-123" not in payload


def test_worker_metrics_record_bounded_outcomes() -> None:
    """The future worker process can expose success and failure baselines."""
    registry = CollectorRegistry()
    metrics = ObservabilityMetrics(registry)

    metrics.record_worker_execution(
        operation=WorkerOperation.PLAN_GENERATION,
        outcome=WorkerOutcome.SUCCESS,
        duration_seconds=0.5,
    )
    payload = generate_latest(registry).decode()

    assert (
        'travel_planner_worker_executions_total{operation="planning.generate",outcome="success"}'
        " 1.0"
    ) in payload
    assert "travel_planner_worker_execution_duration_seconds_count" in payload


def test_metric_registries_are_isolated_per_application() -> None:
    """Multiple create_app calls cannot collide or share test counters."""
    first_registry = CollectorRegistry()
    second_registry = CollectorRegistry()
    first = ObservabilityMetrics(first_registry)
    ObservabilityMetrics(second_registry)

    first.start_http_request("POST")
    first.finish_http_request(
        method="POST",
        route="/api/v1/plans",
        status_code=503,
        duration_seconds=1.0,
    )

    assert 'route="/api/v1/plans"' in generate_latest(first_registry).decode()
    assert 'route="/api/v1/plans"' not in generate_latest(second_registry).decode()


def test_provider_metrics_use_only_code_owned_low_cardinality_labels() -> None:
    """Provider metrics never contain supplier, user, destination, or cache-key data."""
    registry = CollectorRegistry()
    metrics = ObservabilityMetrics(registry)

    metrics.record_provider_call(
        service=ProviderService.GEOCODING,
        operation=ProviderOperation.GEOCODE,
        outcome=ProviderCallOutcome.SUCCESS,
        duration_seconds=0.2,
    )
    metrics.record_provider_cache(
        service=ProviderService.GEOCODING,
        operation=ProviderOperation.GEOCODE,
        outcome=ProviderCacheOutcome.HIT,
    )
    metrics.record_provider_rate_limit(
        service=ProviderService.GEOCODING,
        operation=ProviderOperation.GEOCODE,
        outcome=ProviderRateLimitOutcome.ALLOWED,
    )
    payload = generate_latest(registry).decode()

    assert (
        'travel_planner_provider_calls_total{operation="geocode",outcome="success",'
        'service="geocoding"} 1.0'
    ) in payload
    assert (
        'travel_planner_provider_cache_events_total{operation="geocode",outcome="hit",'
        'service="geocoding"} 1.0'
    ) in payload
    assert (
        'travel_planner_provider_rate_limit_events_total{operation="geocode",outcome="allowed",'
        'service="geocoding"} 1.0'
    ) in payload
    assert "google" not in payload
    assert "京都" not in payload
