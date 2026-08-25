"""Use cases for starting, polling, and reading immutable plans."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import select, text

from travel_planner.api.schemas.plans import (
    CoordinatesResponse,
    CostItemResponse,
    ItineraryDayResponse,
    ItineraryItemResponse,
    PlanResponse,
    PlanSourceResponse,
    PlanStartResponse,
    PlanVersionDetail,
    PlanVersionPage,
    PlanVersionSummary,
    SourceAttributionResponse,
    SourceFactResponse,
    WeatherResponse,
)
from travel_planner.domains.plans.errors import (
    PlanArchivedTripError,
    PlanIdempotencyConflictError,
    PlanNotFoundError,
    PlanStartConflictError,
    PlanVersionNotFoundError,
)
from travel_planner.domains.plans.repository import (
    get_active_plan_job,
    get_idempotent_job,
    get_latest_plan_job,
    get_owned_plan,
    get_owned_plan_version,
    get_plan_by_trip,
    list_owned_plan_versions,
)
from travel_planner.domains.trips.errors import TripNotFoundError
from travel_planner.domains.trips.repository import get_owned_trip
from travel_planner.jobs.models import JobEventPayload, trace_id_from_correlation
from travel_planner.jobs.repository import append_event
from travel_planner.persistence.models import TripStatus, User
from travel_planner.persistence.planning_models import (
    Plan,
    PlanningJob,
    PlanningJobEventType,
    PlanningJobStage,
    PlanningJobStatus,
    PlanningJobType,
    PlanStatus,
    PlanVersion,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from travel_planner.observability.context import CorrelationCarrier


async def start_initial_plan(
    session: AsyncSession,
    *,
    owner: User,
    trip_id: UUID,
    idempotency_key: str,
    correlation: CorrelationCarrier,
    api_prefix: str,
    max_attempts: int,
) -> PlanStartResponse:
    """Confirm requirements and durably enqueue exactly one initial job."""
    request_hash = _start_request_hash(trip_id)
    await _lock_idempotency(
        session,
        owner_id=owner.id,
        job_type=PlanningJobType.INITIAL_PLAN,
        key=idempotency_key,
    )
    previous = await get_idempotent_job(
        session,
        owner_id=owner.id,
        job_type=PlanningJobType.INITIAL_PLAN,
        idempotency_key=idempotency_key,
    )
    if previous is not None:
        if previous.request_hash != request_hash or previous.plan.trip_id != trip_id:
            raise PlanIdempotencyConflictError
        return _start_response(previous, api_prefix=api_prefix, replayed=True)

    trip = await get_owned_trip(
        session,
        trip_id=trip_id,
        owner_id=owner.id,
        for_update=True,
    )
    if trip is None:
        raise TripNotFoundError
    if trip.status is TripStatus.ARCHIVED:
        raise PlanArchivedTripError

    plan = await get_plan_by_trip(session, trip_id=trip.id, for_update=True)
    if plan is None:
        plan = Plan(
            id=uuid4(),
            trip_id=trip.id,
            trip_revision=trip.revision,
            status=PlanStatus.QUEUED,
        )
        session.add(plan)
        await session.flush()
    else:
        active = await get_active_plan_job(session, plan_id=plan.id)
        if active is not None or plan.current_version_id is not None:
            raise PlanStartConflictError
        plan.trip_revision = trip.revision
        plan.status = PlanStatus.QUEUED

    # Confirmation changes lifecycle, not the authoritative requirements revision.
    if trip.status is TripStatus.DRAFT:
        trip.status = TripStatus.READY

    job = PlanningJob(
        id=uuid4(),
        plan_id=plan.id,
        requested_by=owner.id,
        type=PlanningJobType.INITIAL_PLAN,
        status=PlanningJobStatus.QUEUED,
        stage=PlanningJobStage.QUEUED,
        progress=0,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        correlation=correlation.model_dump(mode="json"),
        trace_id=trace_id_from_correlation(correlation),
        max_attempts=max_attempts,
    )
    session.add(job)
    await session.flush()
    await append_event(
        session,
        job=job,
        event_type=PlanningJobEventType.QUEUED,
        payload=JobEventPayload(),
    )
    return _start_response(job, api_prefix=api_prefix, replayed=False)


async def get_plan_response(
    session: AsyncSession,
    *,
    owner: User,
    plan_id: UUID,
) -> PlanResponse:
    """Read an owner-visible plan aggregate."""
    plan = await get_owned_plan(session, plan_id=plan_id, owner_id=owner.id)
    if plan is None:
        raise PlanNotFoundError
    latest_job = await get_latest_plan_job(session, plan_id=plan.id)
    current_version_no = None
    if plan.current_version_id is not None:
        current_version_no = await session.scalar(
            select(PlanVersion.version_no).where(
                PlanVersion.id == plan.current_version_id,
                PlanVersion.plan_id == plan.id,
            )
        )
    return PlanResponse(
        id=plan.id,
        trip_id=plan.trip_id,
        status=plan.status,
        trip_revision=plan.trip_revision,
        current_version_no=current_version_no,
        current_job_id=latest_job.id if latest_job is not None else None,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
    )


async def get_plan_version_page(
    session: AsyncSession,
    *,
    owner: User,
    plan_id: UUID,
    cursor: int | None,
    limit: int,
) -> PlanVersionPage:
    """List owner-visible immutable versions."""
    page = await list_owned_plan_versions(
        session,
        plan_id=plan_id,
        owner_id=owner.id,
        before_version_no=cursor,
        limit=limit,
    )
    if page is None:
        raise PlanNotFoundError
    versions, next_cursor = page
    return PlanVersionPage(
        items=[_version_summary(version) for version in versions],
        next_cursor=next_cursor,
    )


async def get_plan_version_detail(
    session: AsyncSession,
    *,
    owner: User,
    plan_id: UUID,
    version_no: int,
) -> PlanVersionDetail:
    """Read a complete owner-visible immutable snapshot."""
    version = await get_owned_plan_version(
        session,
        plan_id=plan_id,
        version_no=version_no,
        owner_id=owner.id,
    )
    if version is None:
        if await get_owned_plan(session, plan_id=plan_id, owner_id=owner.id) is None:
            raise PlanNotFoundError
        raise PlanVersionNotFoundError

    facts_by_source: dict[UUID, list[SourceFactResponse]] = {}
    source_by_id = {}
    for citation in version.citations:
        source_by_id[citation.source.id] = citation.source
        facts_by_source.setdefault(citation.source.id, []).append(
            SourceFactResponse(
                entity_type=citation.entity_type,
                entity_id=citation.entity_id,
                fact_kind=citation.fact_kind,
            )
        )
    days = [
        ItineraryDayResponse(
            id=day.id,
            local_date=day.local_date,
            ordinal=day.ordinal,
            theme=day.theme,
            notes=day.notes,
            weather=(WeatherResponse.model_validate(day.weather) if day.weather else None),
            warnings=list(day.warnings),
            items=[
                ItineraryItemResponse(
                    id=item.id,
                    place_id=item.place_id,
                    provider_reference_id=item.provider_reference_id,
                    provider_place_id=item.provider_place_id,
                    coordinates=(
                        CoordinatesResponse(
                            latitude=item.latitude,
                            longitude=item.longitude,
                        )
                        if item.latitude is not None and item.longitude is not None
                        else None
                    ),
                    kind=item.kind,
                    title=item.title,
                    start_at=item.start_at,
                    end_at=item.end_at,
                    duration_minutes=item.duration_minutes,
                    transport_mode=item.transport_mode,
                    travel_minutes=item.travel_minutes,
                    distance_meters=item.distance_meters,
                    sequence=item.sequence,
                    locked=item.locked,
                    status=item.status,
                    notes=item.notes,
                )
                for item in sorted(day.items, key=lambda value: value.sequence)
            ],
        )
        for day in sorted(version.days, key=lambda value: value.ordinal)
    ]
    summary = _version_summary(version)
    return PlanVersionDetail(
        **summary.model_dump(),
        plan_id=version.plan_id,
        based_on_version_id=version.based_on_version_id,
        assumptions=list(version.assumptions),
        warnings=list(version.warnings),
        days=days,
        cost_items=[
            CostItemResponse(
                id=item.id,
                day_id=item.day_id,
                itinerary_item_id=item.itinerary_item_id,
                category=item.category,
                description=item.description,
                lower_minor=item.lower_minor,
                upper_minor=item.upper_minor,
                currency=item.currency,
                confidence=item.confidence,
                pricing_basis=item.pricing_basis,
                quantity=item.quantity,
                source_id=item.source_id,
            )
            for item in sorted(version.cost_items, key=lambda value: str(value.id))
        ],
        sources=[
            PlanSourceResponse(
                id=source.id,
                provider_id=source.provider_id,
                storage_policy=source.storage_policy,
                source_url=source.source_url,
                retrieved_at=source.retrieved_at,
                expires_at=source.expires_at,
                attributions=[
                    SourceAttributionResponse.model_validate(attribution)
                    for attribution in source.attributions
                ],
                snapshot_hash=source.snapshot_hash,
                facts=sorted(
                    facts_by_source[source.id],
                    key=lambda fact: (fact.entity_type, str(fact.entity_id), fact.fact_kind),
                ),
            )
            for source in sorted(source_by_id.values(), key=lambda value: str(value.id))
        ],
    )


def _version_summary(version: PlanVersion) -> PlanVersionSummary:
    return PlanVersionSummary(
        id=version.id,
        version_no=version.version_no,
        trigger=version.trigger,
        summary=version.summary,
        validation_status=version.validation_status,
        budget_status=version.budget_status,
        total_cost_lower_minor=version.total_cost_lower_minor,
        total_cost_upper_minor=version.total_cost_upper_minor,
        currency=version.currency,
        timezone=version.timezone,
        created_at=version.created_at,
    )


def _start_response(
    job: PlanningJob,
    *,
    api_prefix: str,
    replayed: bool,
) -> PlanStartResponse:
    prefix = api_prefix.rstrip("/")
    return PlanStartResponse(
        plan_id=job.plan_id,
        job_id=job.id,
        status=job.status,
        events_url=f"{prefix}/jobs/{job.id}/events",
        replayed=replayed,
    )


def _start_request_hash(trip_id: UUID) -> str:
    canonical = json.dumps(
        {"operation": "initial_plan", "schema_version": 1, "trip_id": str(trip_id)},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


async def _lock_idempotency(
    session: AsyncSession,
    *,
    owner_id: UUID,
    job_type: PlanningJobType,
    key: str,
) -> None:
    """Serialize equal keys before observing or mutating aggregate state."""
    if session.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"{owner_id}:{job_type.value}:{key}".encode()).digest()
    lock_key = int.from_bytes(digest[:8], byteorder="big", signed=True)
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": lock_key},
    )


__all__ = [
    "get_plan_response",
    "get_plan_version_detail",
    "get_plan_version_page",
    "start_initial_plan",
]
