"""Asynchronous plan start and immutable plan read endpoints."""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated
from uuid import UUID  # noqa: TC003 - FastAPI resolves at runtime

from fastapi import APIRouter, Header, Query, Request

from travel_planner.api.dependencies.database import DatabaseSession  # noqa: TC001
from travel_planner.api.dependencies.users import CurrentUserDependency  # noqa: TC001
from travel_planner.api.schemas.plans import (
    PlanResponse,
    PlanStartResponse,
    PlanVersionDetail,
    PlanVersionPage,
)
from travel_planner.core.config import Settings
from travel_planner.domains.plans.service import (
    get_plan_response,
    get_plan_version_detail,
    get_plan_version_page,
    start_initial_plan,
)
from travel_planner.observability.context import capture_correlation

router = APIRouter(tags=["plans"])


@router.post(
    "/trips/{trip_id}/plans",
    operation_id="start_initial_plan",
    response_model=PlanStartResponse,
    status_code=HTTPStatus.ACCEPTED,
    summary="Start asynchronous planning",
)
async def start_initial_plan_route(
    trip_id: UUID,
    request: Request,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=128,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$",
        ),
    ],
) -> PlanStartResponse:
    """Confirm one draft and enqueue a durable owner-scoped job."""
    settings = request.app.state.settings
    if not isinstance(settings, Settings):
        raise RuntimeError("Application settings are not configured")
    return await start_initial_plan(
        session,
        owner=current_user,
        trip_id=trip_id,
        idempotency_key=idempotency_key,
        correlation=capture_correlation(),
        api_prefix=settings.api_prefix,
        max_attempts=settings.planning_job_max_attempts,
    )


@router.get(
    "/plans/{plan_id}",
    operation_id="get_plan",
    response_model=PlanResponse,
    summary="Get a plan aggregate",
)
async def get_plan_route(
    plan_id: UUID,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> PlanResponse:
    """Return the current version and newest-job pointers."""
    return await get_plan_response(session, owner=current_user, plan_id=plan_id)


@router.get(
    "/plans/{plan_id}/versions",
    operation_id="list_plan_versions",
    response_model=PlanVersionPage,
    summary="List immutable plan versions",
)
async def list_plan_versions_route(
    plan_id: UUID,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
    cursor: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PlanVersionPage:
    """Return a newest-first page of owner-visible versions."""
    return await get_plan_version_page(
        session,
        owner=current_user,
        plan_id=plan_id,
        cursor=cursor,
        limit=limit,
    )


@router.get(
    "/plans/{plan_id}/versions/{version_no}",
    operation_id="get_plan_version",
    response_model=PlanVersionDetail,
    summary="Get one immutable plan version",
)
async def get_plan_version_route(
    plan_id: UUID,
    version_no: int,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> PlanVersionDetail:
    """Return itinerary, cost, freshness, license, and citation details."""
    return await get_plan_version_detail(
        session,
        owner=current_user,
        plan_id=plan_id,
        version_no=version_no,
    )


__all__ = ["router"]
