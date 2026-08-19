"""Process health endpoints used by local and cloud orchestration."""

from fastapi import APIRouter, status

from travel_planner.api.schemas.health import LivenessResponse, ReadinessResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "/live",
    response_model=LivenessResponse,
    status_code=status.HTTP_200_OK,
    summary="Check process liveness",
)
def get_liveness() -> LivenessResponse:
    """Confirm that the API process is alive."""
    return LivenessResponse()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    status_code=status.HTTP_200_OK,
    summary="Check process readiness",
)
def get_readiness() -> ReadinessResponse:
    """Confirm that all currently configured dependencies are ready."""
    return ReadinessResponse()
