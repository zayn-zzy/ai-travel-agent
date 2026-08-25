"""Top-level API router composition."""

from fastapi import APIRouter

from travel_planner.api.routes.health import router as health_router
from travel_planner.api.routes.jobs import router as jobs_router
from travel_planner.api.routes.metrics import router as metrics_router
from travel_planner.api.routes.plans import router as plans_router
from travel_planner.api.routes.trips import router as trips_router

versioned_router = APIRouter()
versioned_router.include_router(trips_router)
versioned_router.include_router(plans_router)
versioned_router.include_router(jobs_router)


def create_router(api_prefix: str, *, include_metrics: bool) -> APIRouter:
    """Compose process routes and the versioned business API boundary."""
    root_router = APIRouter()
    root_router.include_router(health_router)
    if include_metrics:
        root_router.include_router(metrics_router)
    root_router.include_router(versioned_router, prefix=api_prefix)
    return root_router
