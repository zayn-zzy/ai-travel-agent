"""Process health endpoints used by local and cloud orchestration."""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from travel_planner.api.dependencies.health import get_readiness_checks
from travel_planner.api.schemas.health import (
    REQUIRED_READINESS_CHECKS,
    LivenessResponse,
    ReadinessChecks,
    ReadinessResponse,
    ReadinessStatus,
)

router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "/live",
    response_model=LivenessResponse,
    status_code=status.HTTP_200_OK,
    summary="Check process liveness",
)
async def get_liveness() -> LivenessResponse:
    """Confirm that the API process is alive."""
    return LivenessResponse()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "A required dependency is unavailable.",
            "model": ReadinessResponse,
        }
    },
    status_code=status.HTTP_200_OK,
    summary="Check process readiness",
)
async def get_readiness(
    response: Response,
    checks: Annotated[ReadinessChecks, Depends(get_readiness_checks)],
) -> ReadinessResponse:
    """Confirm that all currently configured dependencies are ready."""
    has_every_required_check = set(checks) == REQUIRED_READINESS_CHECKS
    is_ready = has_every_required_check and all(check == "ready" for check in checks.values())
    readiness_status: ReadinessStatus = "ready" if is_ready else "not_ready"
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status=readiness_status, checks=checks)
