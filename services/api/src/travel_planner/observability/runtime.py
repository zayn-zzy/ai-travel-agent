"""Process-local observability resources shared by API and worker boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter
from prometheus_client import CollectorRegistry

from travel_planner import __version__
from travel_planner.observability.logging import configure_logging
from travel_planner.observability.metrics import ObservabilityMetrics

if TYPE_CHECKING:
    from opentelemetry.trace import Tracer

    from travel_planner.core.config import Settings


@dataclass(frozen=True, slots=True)
class ObservabilityState:
    """Resources scoped to exactly one API or worker application instance."""

    registry: CollectorRegistry
    metrics: ObservabilityMetrics
    tracer_provider: TracerProvider
    tracer: Tracer


def create_observability(
    settings: Settings,
    *,
    span_exporter: SpanExporter | None = None,
) -> ObservabilityState:
    """Configure JSON logs, a private metric registry, and an OpenTelemetry provider."""
    configure_logging(settings)
    registry = CollectorRegistry()
    metrics = ObservabilityMetrics(registry)
    tracer_provider = TracerProvider(resource=_resource_for(settings))
    if span_exporter is not None:
        tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    tracer = tracer_provider.get_tracer("travel_planner", __version__)
    return ObservabilityState(
        registry=registry,
        metrics=metrics,
        tracer_provider=tracer_provider,
        tracer=tracer,
    )


def _resource_for(settings: Settings) -> Resource:
    """Return stable OpenTelemetry resource attributes for the process."""
    return Resource.create(
        {
            "service.name": settings.service_name,
            "service.version": __version__,
            "deployment.environment.name": settings.environment,
        }
    )
