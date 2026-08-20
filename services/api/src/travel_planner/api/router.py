"""Top-level API router composition."""

from fastapi import APIRouter

from travel_planner.api.routes.health import router as health_router

versioned_router = APIRouter()


def create_router(api_prefix: str) -> APIRouter:
    """Compose process routes and the versioned business API boundary."""
    root_router = APIRouter()
    root_router.include_router(health_router)
    root_router.include_router(versioned_router, prefix=api_prefix)
    return root_router
