"""Authenticated Trip resource endpoints."""

from __future__ import annotations

from http import HTTPStatus
from typing import Annotated
from uuid import UUID  # noqa: TC003 - FastAPI resolves the annotation at runtime

from fastapi import APIRouter, Query, Response

from travel_planner.api.dependencies.database import DatabaseSession  # noqa: TC001
from travel_planner.api.dependencies.users import CurrentUserDependency  # noqa: TC001
from travel_planner.api.schemas.trips import TripCreate, TripPage, TripResponse, TripUpdate
from travel_planner.domains.trips.service import (
    archive_trip,
    create_trip,
    get_trip,
    get_trip_page,
    update_trip,
)

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post(
    "",
    operation_id="create_trip",
    response_model=TripResponse,
    status_code=HTTPStatus.CREATED,
    summary="Create a trip requirement",
)
async def create_trip_route(
    payload: TripCreate,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> TripResponse:
    """Create a structured requirement owned by the authenticated user."""
    return await create_trip(session, owner=current_user, payload=payload)


@router.get(
    "",
    operation_id="list_trips",
    response_model=TripPage,
    summary="List the current user's trips",
)
async def list_trips_route(
    current_user: CurrentUserDependency,
    session: DatabaseSession,
    cursor: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    include_archived: Annotated[bool, Query()] = False,
) -> TripPage:
    """Return a cursor page that cannot contain another user's trips."""
    return await get_trip_page(
        session,
        owner=current_user,
        cursor=cursor,
        limit=limit,
        include_archived=include_archived,
    )


@router.get(
    "/{trip_id}",
    operation_id="get_trip",
    response_model=TripResponse,
    summary="Get one trip requirement",
)
async def get_trip_route(
    trip_id: UUID,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> TripResponse:
    """Read one owned requirement, including archived trips."""
    return await get_trip(session, owner=current_user, trip_id=trip_id)


@router.patch(
    "/{trip_id}",
    operation_id="update_trip",
    response_model=TripResponse,
    summary="Update one trip requirement",
)
async def update_trip_route(
    trip_id: UUID,
    payload: TripUpdate,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> TripResponse:
    """Patch an owned, unarchived trip using its last observed revision."""
    return await update_trip(
        session,
        owner=current_user,
        trip_id=trip_id,
        payload=payload,
    )


@router.delete(
    "/{trip_id}",
    operation_id="archive_trip",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Archive one trip requirement",
)
async def archive_trip_route(
    trip_id: UUID,
    current_user: CurrentUserDependency,
    session: DatabaseSession,
) -> Response:
    """Archive instead of physically deleting an owned trip."""
    await archive_trip(session, owner=current_user, trip_id=trip_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)
