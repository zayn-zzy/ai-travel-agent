"""Top-level API router composition."""

from fastapi import APIRouter

from travel_planner.api.routes.health import router as health_router

router = APIRouter()
router.include_router(health_router)
