"""Atomic immutable publication and a provider-neutral snapshot adapter."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import contains_eager

from travel_planner.domains.plans.models import (
    PlanPublicationDraft,
    PublicationAttribution,
    PublicationCostItem,
    PublicationDay,
    PublicationItem,
    PublicationRunAudit,
    PublicationSource,
    PublicationStageAudit,
    PublicationWeather,
    PublishedVersion,
)
from travel_planner.jobs.repository import mark_cancelled, mark_failed, mark_succeeded
from travel_planner.persistence.models import Trip, TripStatus
from travel_planner.persistence.planning_models import (
    AgentRun,
    AgentRunStatus,
    CostItem,
    ItineraryDay,
    ItineraryItem,
    ItineraryItemKind,
    Plan,
    PlanBudgetStatus,
    PlanningJob,
    PlanningJobStatus,
    PlanSourceCitation,
    PlanStatus,
    PlanValidationStatus,
    PlanVersion,
    PlanVersionSource,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

_SAFE_FACT = re.compile(r"[^a-z0-9_]+")


async def publish_plan_version(
    session: AsyncSession,
    *,
    job_id: UUID,
    draft: PlanPublicationDraft,
    worker_id: str,
    attempt_count: int,
) -> PublishedVersion | None:
    """Install a whole snapshot and current pointer in one short transaction."""
    existing = cast(
        "PlanVersion | None",
        await session.scalar(select(PlanVersion).where(PlanVersion.job_id == job_id)),
    )
    if existing is not None:
        return PublishedVersion(
            id=existing.id,
            plan_id=existing.plan_id,
            job_id=existing.job_id,
            version_no=existing.version_no,
        )

    job = cast(
        "PlanningJob | None",
        await session.scalar(
            select(PlanningJob)
            .join(PlanningJob.plan)
            .options(contains_eager(PlanningJob.plan))
            .where(PlanningJob.id == job_id)
            .with_for_update(of=(PlanningJob, Plan))
        ),
    )
    if job is None:
        raise RuntimeError("planning job does not exist")
    if job.status is not PlanningJobStatus.RUNNING:
        raise RuntimeError("only a running planning job can publish")
    if job.worker_id != worker_id or job.attempt_count != attempt_count:
        return None
    if job.cancel_requested_at is not None:
        await mark_cancelled(session, job=job)
        return None
    plan = job.plan
    trip = cast(
        "Trip | None",
        await session.scalar(select(Trip).where(Trip.id == plan.trip_id).with_for_update()),
    )
    if (
        trip is None
        or trip.status is not TripStatus.READY
        or trip.revision != plan.trip_revision
        or plan.trip_revision != draft.trip_revision
    ):
        await mark_failed(session, job=job, error_code="planning_input_invalid")
        return None
    if draft.based_on_version_id is not None:
        based_on_plan_id = await session.scalar(
            select(PlanVersion.plan_id).where(PlanVersion.id == draft.based_on_version_id)
        )
        if based_on_plan_id != plan.id:
            raise RuntimeError("based-on version does not belong to the plan")

    current_max = await session.scalar(
        select(func.max(PlanVersion.version_no)).where(PlanVersion.plan_id == plan.id)
    )
    version_no = int(current_max or 0) + 1
    version_id = uuid4()
    version = PlanVersion(
        id=version_id,
        plan_id=plan.id,
        job_id=job.id,
        version_no=version_no,
        based_on_version_id=draft.based_on_version_id,
        trigger=draft.trigger,
        summary=draft.summary,
        assumptions=list(draft.assumptions),
        warnings=list(draft.warnings),
        validation_status=draft.validation_status,
        budget_status=draft.budget_status,
        total_cost_lower_minor=draft.total_cost_lower_minor,
        total_cost_upper_minor=draft.total_cost_upper_minor,
        currency=draft.currency,
        timezone=draft.timezone,
    )

    sources_by_key: dict[str, PlanVersionSource] = {}
    rows: list[Any] = [version]
    for source_value in draft.sources:
        source = PlanVersionSource(
            id=uuid4(),
            version_id=version_id,
            provider_id=source_value.provider_id,
            storage_policy=source_value.storage_policy,
            source_url=(str(source_value.source_url) if source_value.source_url else None),
            retrieved_at=source_value.retrieved_at,
            expires_at=source_value.expires_at,
            attributions=[
                attribution.model_dump(mode="json", exclude_none=True)
                for attribution in source_value.attributions
            ],
            snapshot_hash=source_value.snapshot_hash,
        )
        sources_by_key[source_value.key] = source
        rows.append(source)

    day_ids: dict[str, UUID] = {}
    item_ids: dict[str, UUID] = {}
    citation_specs: set[tuple[str, UUID, str, str]] = set()
    for source_value in draft.sources:
        for scope in source_value.scopes:
            citation_specs.add((source_value.key, version_id, "version", _safe_fact_kind(scope)))

    for day_value in draft.days:
        day_id = uuid4()
        day_ids[day_value.key] = day_id
        rows.append(
            ItineraryDay(
                id=day_id,
                version_id=version_id,
                local_date=day_value.local_date,
                ordinal=day_value.ordinal,
                theme=day_value.theme,
                start_place_id=day_value.start_place_id,
                notes=day_value.notes,
                weather=(
                    day_value.weather.model_dump(mode="json", exclude_none=True)
                    if day_value.weather is not None
                    else None
                ),
                warnings=list(day_value.warnings),
            )
        )
        for source_key in day_value.source_keys:
            citation_specs.add((source_key, day_id, "day", "routing"))
        if day_value.weather is not None and day_value.weather.source_key is not None:
            citation_specs.add((day_value.weather.source_key, day_id, "weather", "weather"))
        for item_value in day_value.items:
            item_id = uuid4()
            item_ids[item_value.key] = item_id
            rows.append(
                ItineraryItem(
                    id=item_id,
                    day_id=day_id,
                    version_id=version_id,
                    place_id=item_value.place_id,
                    provider_reference_id=item_value.provider_reference_id,
                    provider_place_id=item_value.provider_place_id,
                    latitude=item_value.latitude,
                    longitude=item_value.longitude,
                    kind=item_value.kind,
                    title=item_value.title,
                    start_at=item_value.start_at,
                    end_at=item_value.end_at,
                    duration_minutes=item_value.duration_minutes,
                    transport_mode=item_value.transport_mode,
                    travel_minutes=item_value.travel_minutes,
                    distance_meters=item_value.distance_meters,
                    sequence=item_value.sequence,
                    locked=item_value.locked,
                    status=item_value.status,
                    notes=item_value.notes,
                )
            )
            for source_key in item_value.source_keys:
                citation_specs.add((source_key, item_id, "item", "place_details"))

    for cost_value in draft.cost_items:
        cost_id = uuid4()
        cost_source: PlanVersionSource | None = (
            sources_by_key[cost_value.source_key] if cost_value.source_key is not None else None
        )
        rows.append(
            CostItem(
                id=cost_id,
                version_id=version_id,
                day_id=(
                    day_ids.get(cost_value.day_key) if cost_value.day_key is not None else None
                ),
                itinerary_item_id=(
                    item_ids.get(cost_value.item_key) if cost_value.item_key is not None else None
                ),
                category=cost_value.category,
                description=cost_value.description,
                lower_minor=cost_value.lower_minor,
                upper_minor=cost_value.upper_minor,
                currency=cost_value.currency,
                confidence=cost_value.confidence,
                pricing_basis=cost_value.pricing_basis,
                quantity=cost_value.quantity,
                source_id=cost_source.id if cost_source is not None else None,
            )
        )
        if cost_value.source_key is not None:
            citation_specs.add((cost_value.source_key, cost_id, "cost", "price"))

    for source_key, entity_id, entity_type, fact_kind in citation_specs:
        rows.append(
            PlanSourceCitation(
                id=uuid4(),
                version_id=version_id,
                source_id=sources_by_key[source_key].id,
                entity_type=entity_type,
                entity_id=entity_id,
                fact_kind=fact_kind,
            )
        )

    if draft.audit is not None:
        rows.append(_agent_run_row(job, draft.audit, status=AgentRunStatus.SUCCEEDED))

    # Explicit phases make the composite same-version foreign keys portable to
    # SQLite tests and keep every flush inside this one publication transaction.
    for row_types in (
        (PlanVersion,),
        (PlanVersionSource,),
        (ItineraryDay,),
        (ItineraryItem,),
        (CostItem, PlanSourceCitation, AgentRun),
    ):
        phase = [row for row in rows if isinstance(row, row_types)]
        if phase:
            session.add_all(phase)
            await session.flush()
    plan.current_version_id = version.id
    plan.status = PlanStatus.READY
    await mark_succeeded(session, job=job, version_no=version_no)
    return PublishedVersion(
        id=version.id,
        plan_id=plan.id,
        job_id=job.id,
        version_no=version_no,
    )


def draft_from_published_snapshot(snapshot: object) -> PlanPublicationDraft:
    """Adapt the Agent snapshot structurally without importing the Agent package."""
    citations = tuple(_iter(_read(snapshot, "citations")))
    sources = tuple(
        PublicationSource(
            key=str(_read(citation, "citation_id")),
            provider_id=str(_read(citation, "provider_id")),
            storage_policy="reference_only",
            source_url=_optional(citation, "source_url"),
            retrieved_at=_read(citation, "retrieved_at"),
            expires_at=_read(citation, "expires_at"),
            attributions=tuple(
                PublicationAttribution(
                    text=str(_read(attribution, "text")),
                    url=_optional(attribution, "url"),
                )
                for attribution in _iter(_read(citation, "attributions"))
            ),
            scopes=tuple(str(scope) for scope in _iter(_read(citation, "scopes"))),
        )
        for citation in citations
    )

    weather = _read(snapshot, "weather")
    weather_kind = _enum_value(_read(weather, "kind"))
    weather_by_date = {_read(day, "local_date"): day for day in _iter(_read(weather, "days"))}
    global_weather_sources = tuple(str(item) for item in _iter(_read(weather, "citation_ids")))

    item_keys: dict[str, str] = {}
    cost_day_keys: dict[str, str] = {}
    cost_item_keys: dict[str, str] = {}
    publication_days: list[PublicationDay] = []
    for day_ordinal, day in enumerate(_iter(_read(snapshot, "days")), start=1):
        day_key = f"day-{day_ordinal}"
        items: list[PublicationItem] = []
        for sequence, item in enumerate(_iter(_read(day, "items")), start=1):
            original_item_id = str(_read(item, "item_id"))
            item_key = f"item-{day_ordinal}-{sequence}"
            item_keys[original_item_id] = item_key
            for cost_id in _iter(_read(item, "cost_ids")):
                cost_day_keys[str(cost_id)] = day_key
                cost_item_keys[str(cost_id)] = item_key
            starts_at = _read(item, "starts_at")
            ends_at = _read(item, "ends_at")
            location = _read(item, "location")
            travel_seconds = int(_read(item, "travel_from_previous_seconds"))
            items.append(
                PublicationItem(
                    key=item_key,
                    kind=ItineraryItemKind.ACTIVITY,
                    title=str(_read(item, "title")),
                    start_at=starts_at,
                    end_at=ends_at,
                    duration_minutes=max(
                        1,
                        math.ceil((ends_at - starts_at).total_seconds() / 60),
                    ),
                    sequence=sequence,
                    provider_place_id=str(_read(item, "place_id")),
                    latitude=float(_read(location, "latitude")),
                    longitude=float(_read(location, "longitude")),
                    transport_mode=_enum_value(_read(day, "travel_mode")),
                    travel_minutes=math.ceil(travel_seconds / 60),
                    notes=str(_read(item, "rationale"))[:2000],
                    source_keys=tuple(str(value) for value in _iter(_read(item, "citation_ids"))),
                )
            )
        local_date = _read(day, "local_date")
        daily_weather = weather_by_date.get(local_date)
        if weather_kind == "unavailable":
            weather_value = PublicationWeather(
                kind="unavailable",
                unavailable_reason=str(_read(weather, "unavailable_reason")),
            )
        elif daily_weather is None:
            weather_value = None
        else:
            daily_sources = tuple(
                str(value) for value in _iter(_read(daily_weather, "citation_ids"))
            )
            weather_value = PublicationWeather(
                kind=weather_kind,
                condition=str(_read(daily_weather, "condition")),
                temperature_min_celsius=float(_read(daily_weather, "temperature_min_celsius")),
                temperature_max_celsius=float(_read(daily_weather, "temperature_max_celsius")),
                precipitation_probability_percent=_optional(
                    daily_weather, "precipitation_probability_percent"
                ),
                precipitation_millimeters=_optional(daily_weather, "precipitation_millimeters"),
                wind_speed_kph=_optional(daily_weather, "wind_speed_kph"),
                source_key=(daily_sources or global_weather_sources)[0],
            )
        publication_days.append(
            PublicationDay(
                key=day_key,
                local_date=local_date,
                ordinal=day_ordinal,
                weather=weather_value,
                source_keys=tuple(str(value) for value in _iter(_read(day, "route_citation_ids"))),
                items=tuple(items),
            )
        )

    budget = _read(snapshot, "budget")
    lower = _read(budget, "total_lower_minor")
    upper = _read(budget, "total_upper_minor")
    if lower is None or upper is None:
        raise ValueError("a published plan requires complete budget totals")
    cost_items = tuple(
        PublicationCostItem(
            key=f"cost-{position}",
            day_key=cost_day_keys.get(str(_read(line, "cost_id"))),
            item_key=cost_item_keys.get(str(_read(line, "cost_id"))),
            category=_enum_value(_read(line, "category")),
            description=str(_read(line, "assumption"))[:500],
            lower_minor=int(_read(line, "lower_minor")),
            upper_minor=int(_read(line, "upper_minor")),
            currency=str(_read(line, "currency")),
            confidence="deterministic",
            pricing_basis=_enum_value(_read(line, "pricing_basis")),
        )
        for position, line in enumerate(_iter(_read(budget, "lines")), start=1)
    )
    audit = audit_from_value(_read(snapshot, "audit"))
    warnings = tuple(_enum_value(value) for value in _iter(_read(snapshot, "warnings")))
    return PlanPublicationDraft(
        trip_revision=int(_read(snapshot, "trip_revision")),
        summary=str(_read(snapshot, "summary")),
        assumptions=tuple(str(_read(line, "assumption")) for line in _iter(_read(budget, "lines"))),
        warnings=warnings,
        validation_status=(
            PlanValidationStatus.DEGRADED if warnings else PlanValidationStatus.VALID
        ),
        budget_status=PlanBudgetStatus(_enum_value(_read(budget, "status"))),
        total_cost_lower_minor=int(lower),
        total_cost_upper_minor=int(upper),
        currency=str(_read(budget, "currency")),
        timezone=str(_read(snapshot, "timezone")),
        sources=sources,
        days=tuple(publication_days),
        cost_items=cost_items,
        audit=audit,
    )


def audit_from_value(audit_value: object) -> PublicationRunAudit:
    """Normalize only bounded usage counters from a duck-typed Agent audit."""
    return PublicationRunAudit(
        input_hash=str(_read(audit_value, "input_hash")),
        model=str(_read(audit_value, "model")),
        stages=tuple(
            PublicationStageAudit(
                stage=_enum_value(_read(stage, "stage")),
                model_calls=int(_read(stage, "model_calls")),
                input_tokens=int(_read(stage, "input_tokens")),
                output_tokens=int(_read(stage, "output_tokens")),
                cost_microusd=int(_read(stage, "cost_microusd")),
                tool_calls=int(_read(stage, "tool_calls")),
                elapsed_milliseconds=int(_read(stage, "elapsed_milliseconds")),
            )
            for stage in _iter(_read(audit_value, "stages"))
        ),
        total_input_tokens=int(_read(audit_value, "total_input_tokens")),
        total_output_tokens=int(_read(audit_value, "total_output_tokens")),
        total_cost_microusd=int(_read(audit_value, "total_cost_microusd")),
        total_tool_calls=int(_read(audit_value, "total_tool_calls")),
        wall_clock_milliseconds=int(_read(audit_value, "wall_clock_milliseconds")),
        repair_attempts=int(_read(audit_value, "repair_attempts")),
    )


def add_agent_run_audit(
    session: AsyncSession,
    *,
    job: PlanningJob,
    audit: PublicationRunAudit,
    status: AgentRunStatus,
) -> None:
    """Stage one privacy-minimized audit row in the caller's short transaction."""
    session.add(_agent_run_row(job, audit, status=status))


def _agent_run_row(
    job: PlanningJob,
    audit: PublicationRunAudit,
    *,
    status: AgentRunStatus,
) -> AgentRun:
    finished_at = datetime.now(timezone.utc)
    return AgentRun(
        id=uuid4(),
        job_id=job.id,
        agent_name="planning_workflow",
        model=audit.model,
        prompt_version=audit.prompt_version,
        input_hash=audit.input_hash,
        audit=audit.model_dump(mode="json"),
        token_usage={
            "input_tokens": audit.total_input_tokens,
            "output_tokens": audit.total_output_tokens,
            "tool_calls": audit.total_tool_calls,
        },
        cost_microusd=audit.total_cost_microusd,
        status=status,
        trace_id=job.trace_id,
        started_at=job.started_at,
        finished_at=finished_at,
    )


def _safe_fact_kind(value: str) -> str:
    normalized = _SAFE_FACT.sub("_", value.casefold()).strip("_")
    return (normalized or "source")[:64]


def _read(value: object, name: str) -> Any:
    if isinstance(value, Mapping):
        if name not in value:
            raise ValueError(f"published snapshot omitted {name}")
        return value[name]
    try:
        return getattr(value, name)
    except AttributeError:
        raise ValueError(f"published snapshot omitted {name}") from None


def _optional(value: object, name: str) -> Any | None:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _iter(value: object) -> Iterable[Any]:
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Iterable):
        raise ValueError("published snapshot collection has an invalid shape")
    return value


def _enum_value(value: object) -> str:
    raw = getattr(value, "value", value)
    if not isinstance(raw, str):
        raise ValueError("published snapshot enum has an invalid shape")
    return raw


__all__ = [
    "add_agent_run_audit",
    "audit_from_value",
    "draft_from_published_snapshot",
    "publish_plan_version",
]
