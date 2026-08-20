"""Dependency providers for process readiness checks."""

from typing import Annotated

from fastapi import Depends, Request

from travel_planner.api.schemas.health import ReadinessChecks
from travel_planner.core.config import Settings
from travel_planner.core.readiness import collect_readiness_checks


def get_runtime_settings(request: Request) -> Settings:
    """Return the validated settings attached by the application factory."""
    settings = request.app.state.settings
    if not isinstance(settings, Settings):
        raise RuntimeError("Application settings are not configured")
    return settings


async def get_readiness_checks(
    settings: Annotated[Settings, Depends(get_runtime_settings)],
) -> ReadinessChecks:
    """Return the status of dependencies required to receive traffic."""
    return await collect_readiness_checks(settings)
