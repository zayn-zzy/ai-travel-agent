"""Low-cardinality Prometheus metrics owned by one application process."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

if TYPE_CHECKING:
    from travel_planner.providers.contracts import ProviderService
    from travel_planner.providers.telemetry import (
        ProviderCacheOutcome,
        ProviderCallOutcome,
        ProviderOperation,
        ProviderRateLimitOutcome,
    )

_HTTP_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
_WORKER_DURATION_BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60)
_PROVIDER_DURATION_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10)


class WorkerOperation(str, Enum):
    """Code-owned worker operations permitted in spans and metric labels."""

    PLAN_GENERATION = "planning.generate"
    PLAN_REPLANNING = "planning.replan"


class WorkerOutcome(str, Enum):
    """Bounded worker outcomes permitted in metric labels."""

    SUCCESS = "success"
    FAILURE = "failure"


class ErrorComponent(str, Enum):
    """Process components permitted in error metric labels."""

    API = "api"
    WORKER = "worker"


class ErrorKind(str, Enum):
    """Boundary-owned error categories permitted in metric labels."""

    APPLICATION = "application"
    HTTP = "http"
    STREAM = "stream"
    UNHANDLED = "unhandled"
    VALIDATION = "validation"


class ObservabilityMetrics:
    """Application-scoped collectors that avoid the module-global registry."""

    def __init__(self, registry: CollectorRegistry) -> None:
        self.http_requests_total = Counter(
            "travel_planner_http_requests_total",
            "Completed HTTP requests.",
            labelnames=("method", "route", "status_class"),
            registry=registry,
        )
        self.http_request_duration_seconds = Histogram(
            "travel_planner_http_request_duration_seconds",
            "HTTP request duration in seconds.",
            labelnames=("method", "route"),
            buckets=_HTTP_DURATION_BUCKETS,
            registry=registry,
        )
        self.http_requests_in_progress = Gauge(
            "travel_planner_http_requests_in_progress",
            "HTTP requests currently being served.",
            labelnames=("method",),
            registry=registry,
        )
        self.application_errors_total = Counter(
            "travel_planner_application_errors_total",
            "Errors handled at an application boundary.",
            labelnames=("component", "kind"),
            registry=registry,
        )
        self.worker_executions_total = Counter(
            "travel_planner_worker_executions_total",
            "Completed worker executions.",
            labelnames=("operation", "outcome"),
            registry=registry,
        )
        self.worker_execution_duration_seconds = Histogram(
            "travel_planner_worker_execution_duration_seconds",
            "Worker execution duration in seconds.",
            labelnames=("operation", "outcome"),
            buckets=_WORKER_DURATION_BUCKETS,
            registry=registry,
        )
        self.provider_calls_total = Counter(
            "travel_planner_provider_calls_total",
            "Completed external provider calls.",
            labelnames=("service", "operation", "outcome"),
            registry=registry,
        )
        self.provider_call_duration_seconds = Histogram(
            "travel_planner_provider_call_duration_seconds",
            "External provider call duration in seconds.",
            labelnames=("service", "operation", "outcome"),
            buckets=_PROVIDER_DURATION_BUCKETS,
            registry=registry,
        )
        self.provider_cache_events_total = Counter(
            "travel_planner_provider_cache_events_total",
            "Provider cache outcomes.",
            labelnames=("service", "operation", "outcome"),
            registry=registry,
        )
        self.provider_rate_limit_events_total = Counter(
            "travel_planner_provider_rate_limit_events_total",
            "Provider local rate-limit outcomes.",
            labelnames=("service", "operation", "outcome"),
            registry=registry,
        )

    def start_http_request(self, method: str) -> None:
        """Increment the bounded in-progress request gauge."""
        self.http_requests_in_progress.labels(method=method).inc()

    def finish_http_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        """Record a completed request using only bounded labels."""
        self.http_requests_in_progress.labels(method=method).dec()
        self.http_requests_total.labels(
            method=method,
            route=route,
            status_class=_status_class(status_code),
        ).inc()
        self.http_request_duration_seconds.labels(method=method, route=route).observe(
            duration_seconds
        )

    def record_error(self, *, component: ErrorComponent, kind: ErrorKind) -> None:
        """Count a categorized boundary error without exception text or IDs."""
        self.application_errors_total.labels(component=component.value, kind=kind.value).inc()

    def record_worker_execution(
        self,
        *,
        operation: WorkerOperation,
        outcome: WorkerOutcome,
        duration_seconds: float,
    ) -> None:
        """Record one worker wrapper outcome using a code-owned operation label."""
        self.worker_executions_total.labels(
            operation=operation.value,
            outcome=outcome.value,
        ).inc()
        self.worker_execution_duration_seconds.labels(
            operation=operation.value,
            outcome=outcome.value,
        ).observe(duration_seconds)

    def record_provider_call(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderCallOutcome,
        duration_seconds: float,
    ) -> None:
        """Record an outbound call using only code-owned bounded labels."""
        labels = {
            "service": service.value,
            "operation": operation.value,
            "outcome": outcome.value,
        }
        self.provider_calls_total.labels(**labels).inc()
        self.provider_call_duration_seconds.labels(**labels).observe(duration_seconds)

    def record_provider_cache(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderCacheOutcome,
    ) -> None:
        """Record a cache event without supplier, key, user, or destination data."""
        self.provider_cache_events_total.labels(
            service=service.value,
            operation=operation.value,
            outcome=outcome.value,
        ).inc()

    def record_provider_rate_limit(
        self,
        *,
        service: ProviderService,
        operation: ProviderOperation,
        outcome: ProviderRateLimitOutcome,
    ) -> None:
        """Record a bounded local admission result."""
        self.provider_rate_limit_events_total.labels(
            service=service.value,
            operation=operation.value,
            outcome=outcome.value,
        ).inc()


def _status_class(status_code: int) -> str:
    """Collapse concrete HTTP statuses into a bounded Prometheus label."""
    if 100 <= status_code <= 599:
        return f"{status_code // 100}xx"
    return "unknown"
