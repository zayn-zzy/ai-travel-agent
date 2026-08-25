"""End-to-end API tests for durable initial planning and immutable publication."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from http import HTTPStatus
from typing import TYPE_CHECKING, cast
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from travel_planner.api.dependencies.auth import get_current_principal
from travel_planner.api.dependencies.database import get_database, get_database_session
from travel_planner.auth.security import CurrentPrincipal
from travel_planner.core.config import Settings
from travel_planner.domains.plans.models import (
    PlanPublicationDraft,
    PublicationAttribution,
    PublicationCostItem,
    PublicationDay,
    PublicationItem,
    PublicationRunAudit,
    PublicationSource,
    PublicationWeather,
)
from travel_planner.domains.plans.publication import publish_plan_version
from travel_planner.jobs.repository import (
    checkpoint_job,
    claim_next_job,
    get_job,
    mark_cancelled,
    schedule_retry,
)
from travel_planner.main import create_app
from travel_planner.persistence import Base
from travel_planner.persistence.database import Database
from travel_planner.persistence.planning_models import (
    ItineraryItemKind,
    PlanBudgetStatus,
    PlanningJobStage,
    PlanValidationStatus,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator
    from pathlib import Path

    from travel_planner.jobs.models import ClaimedPlanningJob


@dataclass(slots=True)
class _PrincipalState:
    subject: str = "cognito|planning-owner"


@dataclass(frozen=True, slots=True)
class _PlanningHarness:
    client: TestClient
    principal: _PrincipalState
    database: Database


@pytest.fixture
def planning_api(tmp_path: Path) -> Iterator[_PlanningHarness]:
    """Serve the real planning stack over disposable async SQLite."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'planning-api.sqlite3'}",
        poolclass=NullPool,
    )

    async def create_schema() -> None:
        async with engine.begin() as connection:
            await connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(create_schema())
    session_factory = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    database = Database(engine)
    principal = _PrincipalState()
    app = create_app(Settings(environment="test"))

    async def session_override() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            await session.execute(__import__("sqlalchemy").text("PRAGMA foreign_keys=ON"))
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def principal_override() -> CurrentPrincipal:
        return CurrentPrincipal(
            sub=principal.subject,
            username=None,
            scopes=frozenset(),
        )

    app.dependency_overrides[get_database_session] = session_override
    app.dependency_overrides[get_database] = lambda: database
    app.dependency_overrides[get_current_principal] = principal_override
    try:
        with TestClient(app) as client:
            yield _PlanningHarness(client=client, principal=principal, database=database)
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def _trip_payload(*, destination: str = "Kyoto, Japan") -> dict[str, object]:
    return {
        "destination": destination,
        "start_date": "2026-10-10",
        "end_date": "2026-10-10",
        "budget": {"amount_minor": 100_000, "currency": "JPY"},
        "party": [{"age_group": "adult", "mobility_profile": "standard", "count": 2}],
        "preferences": [],
        "pace": "moderate",
        "timezone": "Asia/Tokyo",
    }


def _create_trip(
    harness: _PlanningHarness,
    *,
    destination: str = "Kyoto, Japan",
) -> dict[str, object]:
    response = harness.client.post("/api/v1/trips", json=_trip_payload(destination=destination))
    assert response.status_code == HTTPStatus.CREATED
    return cast("dict[str, object]", response.json())


def test_initial_plan_is_atomic_idempotent_and_locks_requirements(
    planning_api: _PlanningHarness,
) -> None:
    """Start confirms a draft without changing revision and replays equal keys."""
    trip = _create_trip(planning_api)
    path = f"/api/v1/trips/{trip['id']}/plans"
    started = planning_api.client.post(path, headers={"Idempotency-Key": "initial-1"})
    assert started.status_code == HTTPStatus.ACCEPTED
    assert started.json()["status"] == "queued"
    assert started.json()["replayed"] is False
    assert started.json()["events_url"].endswith(f"/jobs/{started.json()['job_id']}/events")

    replayed = planning_api.client.post(path, headers={"Idempotency-Key": "initial-1"})
    assert replayed.status_code == HTTPStatus.ACCEPTED
    assert replayed.json()["job_id"] == started.json()["job_id"]
    assert replayed.json()["replayed"] is True

    confirmed = planning_api.client.get(f"/api/v1/trips/{trip['id']}").json()
    assert confirmed["status"] == "ready"
    assert confirmed["revision"] == 1
    locked = planning_api.client.patch(
        f"/api/v1/trips/{trip['id']}",
        json={"revision": 1, "title": "late mutation"},
    )
    assert locked.status_code == HTTPStatus.CONFLICT
    assert locked.json()["code"] == "trip_locked"

    other_trip = _create_trip(planning_api, destination="Osaka, Japan")
    conflict = planning_api.client.post(
        f"/api/v1/trips/{other_trip['id']}/plans",
        headers={"Idempotency-Key": "initial-1"},
    )
    assert conflict.status_code == HTTPStatus.CONFLICT
    assert conflict.json()["code"] == "idempotency_key_conflict"


def test_archived_and_cross_owner_plan_access_are_hidden_or_rejected(
    planning_api: _PlanningHarness,
) -> None:
    trip = _create_trip(planning_api)
    assert planning_api.client.delete(f"/api/v1/trips/{trip['id']}").status_code == 204
    archived = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "archived-plan"},
    )
    assert archived.status_code == HTTPStatus.CONFLICT
    assert archived.json()["code"] == "trip_archived"

    active_trip = _create_trip(planning_api, destination="Nara, Japan")
    started = planning_api.client.post(
        f"/api/v1/trips/{active_trip['id']}/plans",
        headers={"Idempotency-Key": "owner-plan"},
    ).json()
    planning_api.principal.subject = "cognito|planning-other"
    assert planning_api.client.get(f"/api/v1/jobs/{started['job_id']}").status_code == 404
    assert planning_api.client.get(f"/api/v1/plans/{started['plan_id']}").status_code == 404


def test_job_poll_cancel_and_sse_replay(planning_api: _PlanningHarness) -> None:
    trip = _create_trip(planning_api)
    started = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "cancel-plan"},
    ).json()
    polled = planning_api.client.get(f"/api/v1/jobs/{started['job_id']}")
    assert polled.status_code == 200
    assert polled.json()["latest_event"]["type"] == "job.queued"

    cancelled = planning_api.client.post(f"/api/v1/jobs/{started['job_id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["latest_event"]["type"] == "job.cancelled"

    events = planning_api.client.get(f"/api/v1/jobs/{started['job_id']}/events")
    assert events.status_code == 200
    assert "event: job.queued" in events.text
    assert "event: job.cancelled" in events.text
    invalid = planning_api.client.get(
        f"/api/v1/jobs/{started['job_id']}/events",
        headers={"Last-Event-ID": "99999999999999999999"},
    )
    assert invalid.status_code == HTTPStatus.BAD_REQUEST
    assert invalid.json()["code"] == "job_event_cursor_invalid"


def test_atomic_publication_exposes_budget_coordinates_and_source_policy(
    planning_api: _PlanningHarness,
) -> None:
    trip = _create_trip(planning_api)
    started = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "publish-plan"},
    ).json()
    claimed = asyncio.run(_claim(planning_api.database))
    assert claimed is not None
    asyncio.run(
        _publish(planning_api.database, claimed.id, claimed.worker_id, claimed.attempt_count)
    )

    plan = planning_api.client.get(f"/api/v1/plans/{started['plan_id']}")
    assert plan.status_code == 200
    assert plan.json()["status"] == "ready"
    assert plan.json()["current_version_no"] == 1

    versions = planning_api.client.get(f"/api/v1/plans/{started['plan_id']}/versions")
    assert versions.json()["items"][0]["budget_status"] == "within"
    assert versions.json()["items"][0]["timezone"] == "Asia/Tokyo"
    detail = planning_api.client.get(f"/api/v1/plans/{started['plan_id']}/versions/1")
    assert detail.status_code == 200
    body = detail.json()
    assert body["budget_status"] == "within"
    assert body["timezone"] == "Asia/Tokyo"
    assert body["days"][0]["items"][0]["provider_place_id"] == "google-place-opaque"
    assert body["days"][0]["items"][0]["coordinates"] == {
        "latitude": 35.0116,
        "longitude": 135.7681,
    }
    assert body["sources"][0]["storage_policy"] == "reference_only"
    assert body["sources"][0]["expires_at"] > body["sources"][0]["retrieved_at"]
    assert body["sources"][0]["facts"]
    asyncio.run(
        _assert_canonical_source_isolation(
            planning_api.database,
            source_id=body["sources"][0]["id"],
        )
    )
    assert planning_api.client.get(f"/api/v1/plans/{started['plan_id']}/versions/1").json() == body


def test_publication_rechecks_trip_after_claim(planning_api: _PlanningHarness) -> None:
    """Archiving during Agent execution fences the stale result from current."""
    trip = _create_trip(planning_api)
    started = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "archive-during-run"},
    ).json()
    claimed = asyncio.run(_claim(planning_api.database))
    assert claimed is not None
    assert planning_api.client.delete(f"/api/v1/trips/{trip['id']}").status_code == 204
    asyncio.run(
        _publish(
            planning_api.database,
            claimed.id,
            claimed.worker_id,
            claimed.attempt_count,
            expect_published=False,
        )
    )
    job = planning_api.client.get(f"/api/v1/jobs/{started['job_id']}").json()
    plan = planning_api.client.get(f"/api/v1/plans/{started['plan_id']}").json()
    assert job["status"] == "failed"
    assert job["error_code"] == "planning_input_invalid"
    assert plan["current_version_no"] is None


def test_retry_restarts_progress_and_fences_the_abandoned_attempt(
    planning_api: _PlanningHarness,
) -> None:
    """A retry restarts requirements while stale worker tokens cannot write."""
    trip = _create_trip(planning_api)
    started = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "retry-fencing"},
    ).json()
    result = asyncio.run(_retry_and_fence(planning_api.database))
    assert result == (None, False, 2)
    polled = planning_api.client.get(f"/api/v1/jobs/{started['job_id']}").json()
    assert polled["attempt_count"] == 2
    assert polled["stage"] == "requirements"


def test_retry_exhaustion_becomes_terminal_failure(planning_api: _PlanningHarness) -> None:
    """Configured attempt bounds stop poison jobs from looping forever."""
    trip = _create_trip(planning_api)
    started = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "retry-exhaustion"},
    ).json()
    asyncio.run(_exhaust_retries(planning_api.database))
    polled = planning_api.client.get(f"/api/v1/jobs/{started['job_id']}").json()
    assert polled["status"] == "failed"
    assert polled["attempt_count"] == polled["max_attempts"] == 2


def test_running_cancellation_is_observed_at_a_checkpoint(
    planning_api: _PlanningHarness,
) -> None:
    """Running cancellation is cooperative and becomes a terminal event."""
    trip = _create_trip(planning_api)
    started = planning_api.client.post(
        f"/api/v1/trips/{trip['id']}/plans",
        headers={"Idempotency-Key": "running-cancel"},
    ).json()
    claimed = asyncio.run(_claim(planning_api.database))
    assert claimed is not None
    requested = planning_api.client.post(f"/api/v1/jobs/{started['job_id']}/cancel")
    assert requested.json()["status"] == "running"
    assert requested.json()["cancel_requested"] is True
    asyncio.run(_observe_cancel(planning_api.database, claimed))
    terminal = planning_api.client.get(f"/api/v1/jobs/{started['job_id']}").json()
    assert terminal["status"] == "cancelled"


async def _claim(database: Database) -> ClaimedPlanningJob | None:
    async with database.transaction() as session:
        await session.execute(__import__("sqlalchemy").text("PRAGMA foreign_keys=ON"))
        return await claim_next_job(session, worker_id="test-worker", lease_seconds=180)


async def _retry_and_fence(database: Database) -> tuple[bool | None, bool, int]:
    first = await _claim(database)
    assert first is not None
    async with database.transaction() as session:
        await checkpoint_job(
            session,
            job_id=first.id,
            stage=PlanningJobStage.RESEARCH,
            progress=35,
            worker_id=first.worker_id,
            attempt_count=first.attempt_count,
        )
        job = await get_job(session, job_id=first.id, for_update=True)
        assert job is not None
        await schedule_retry(
            session,
            job=job,
            error_code="research_unavailable",
            retry_after_seconds=1,
            now=datetime.now(timezone.utc) - timedelta(seconds=2),
        )
    async with database.transaction() as session:
        second = await claim_next_job(session, worker_id="replacement", lease_seconds=180)
    assert second is not None
    async with database.transaction() as session:
        stale = await checkpoint_job(
            session,
            job_id=first.id,
            stage=PlanningJobStage.REQUIREMENTS,
            progress=10,
            worker_id=first.worker_id,
            attempt_count=first.attempt_count,
        )
    async with database.transaction() as session:
        current = await checkpoint_job(
            session,
            job_id=second.id,
            stage=PlanningJobStage.REQUIREMENTS,
            progress=10,
            worker_id=second.worker_id,
            attempt_count=second.attempt_count,
        )
    return stale, bool(current), second.attempt_count


async def _exhaust_retries(database: Database) -> None:
    first = await _claim(database)
    assert first is not None
    async with database.transaction() as session:
        job = await get_job(session, job_id=first.id, for_update=True)
        assert job is not None
        await schedule_retry(
            session,
            job=job,
            error_code="model_unavailable",
            retry_after_seconds=1,
            now=datetime.now(timezone.utc) - timedelta(seconds=2),
        )
    async with database.transaction() as session:
        second = await claim_next_job(session, worker_id="second-worker", lease_seconds=180)
    assert second is not None
    async with database.transaction() as session:
        job = await get_job(session, job_id=second.id, for_update=True)
        assert job is not None
        was_requeued = await schedule_retry(
            session,
            job=job,
            error_code="model_unavailable",
            retry_after_seconds=1,
        )
        assert was_requeued is False


async def _observe_cancel(database: Database, claimed: ClaimedPlanningJob) -> None:
    async with database.transaction() as session:
        requested = await checkpoint_job(
            session,
            job_id=claimed.id,
            stage=PlanningJobStage.REQUIREMENTS,
            progress=10,
            worker_id=claimed.worker_id,
            attempt_count=claimed.attempt_count,
        )
        assert requested is True
        job = await get_job(session, job_id=claimed.id, for_update=True)
        assert job is not None
        await mark_cancelled(session, job=job)


async def _assert_canonical_source_isolation(database: Database, *, source_id: str) -> None:
    """Canonical T206 rows cannot shadow or mutate a version-owned source."""
    # SQLAlchemy's SQLite Uuid columns store UUIDs as 32 hexadecimal digits;
    # raw text statements do not apply the column's bind processor for us.
    stored_source_id = UUID(source_id).hex
    async with database.transaction() as session:
        await session.execute(text("PRAGMA foreign_keys=ON"))
        await session.execute(
            text(
                "INSERT INTO sources "
                "(id, provider_id, storage_policy, retrieved_at, expires_at) "
                "VALUES (:id, 'canonical_shadow', 'licensed_persistent', "
                "'2026-10-01 00:00:00+00:00', '2026-10-02 00:00:00+00:00')"
            ),
            {"id": stored_source_id},
        )
        await session.execute(
            text("UPDATE sources SET provider_id = 'canonical_updated' WHERE id = :id"),
            {"id": stored_source_id},
        )


async def _publish(
    database: Database,
    job_id: UUID,
    worker_id: str,
    attempt_count: int,
    *,
    expect_published: bool = True,
) -> None:
    now = datetime.now(timezone.utc)
    draft = PlanPublicationDraft(
        trip_revision=1,
        summary="A cited one-day Kyoto plan",
        validation_status=PlanValidationStatus.VALID,
        budget_status=PlanBudgetStatus.WITHIN,
        total_cost_lower_minor=10_000,
        total_cost_upper_minor=12_000,
        currency="JPY",
        timezone="Asia/Tokyo",
        sources=(
            PublicationSource(
                key="src_weather",
                provider_id="open_meteo",
                storage_policy="reference_only",
                retrieved_at=now,
                expires_at=now + timedelta(hours=1),
                attributions=(PublicationAttribution(text="Weather source"),),
                scopes=("weather", "place_details"),
            ),
        ),
        days=(
            PublicationDay(
                key="day-1",
                local_date=date(2026, 10, 10),
                ordinal=1,
                weather=PublicationWeather(
                    kind="forecast",
                    condition="clear",
                    temperature_min_celsius=15,
                    temperature_max_celsius=22,
                    source_key="src_weather",
                ),
                items=(
                    PublicationItem(
                        key="item-1",
                        kind=ItineraryItemKind.ACTIVITY,
                        title="Kiyomizu-dera",
                        # UTC is still October 9; destination-local date is October 10.
                        start_at=datetime(2026, 10, 9, 16, tzinfo=timezone.utc),
                        end_at=datetime(2026, 10, 9, 17, tzinfo=timezone.utc),
                        duration_minutes=60,
                        sequence=1,
                        provider_place_id="google-place-opaque",
                        latitude=35.0116,
                        longitude=135.7681,
                        source_keys=("src_weather",),
                    ),
                ),
            ),
        ),
        cost_items=(
            PublicationCostItem(
                key="cost-1",
                day_key="day-1",
                item_key="item-1",
                category="activity",
                description="Admission estimate",
                lower_minor=10_000,
                upper_minor=12_000,
                currency="JPY",
                confidence="high",
                pricing_basis="party",
            ),
        ),
        audit=PublicationRunAudit(
            input_hash="a" * 64,
            model="test-model",
        ),
    )
    async with database.transaction() as session:
        await session.execute(__import__("sqlalchemy").text("PRAGMA foreign_keys=ON"))
        result = await publish_plan_version(
            session,
            job_id=job_id,
            draft=draft,
            worker_id=worker_id,
            attempt_count=attempt_count,
        )
        assert (result is not None) is expect_published
