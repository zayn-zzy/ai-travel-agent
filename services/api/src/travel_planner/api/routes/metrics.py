"""Private scrape endpoint for process-local Prometheus metrics."""

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from travel_planner.observability.runtime import ObservabilityState

METRICS_PATH = "/metrics"

router = APIRouter(tags=["observability"])


@router.get(METRICS_PATH, include_in_schema=False)
async def get_metrics(request: Request) -> Response:
    """Expose this process registry for an internal Prometheus scraper."""
    observability = getattr(request.app.state, "observability", None)
    if not isinstance(observability, ObservabilityState):
        raise RuntimeError("Application observability is not configured")
    return Response(
        content=generate_latest(observability.registry),
        headers={
            "Cache-Control": "no-store",
            "Content-Type": CONTENT_TYPE_LATEST,
        },
    )
