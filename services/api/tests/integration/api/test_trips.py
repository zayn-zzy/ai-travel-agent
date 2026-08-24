"""End-to-end HTTP tests for authenticated Trip requirement resources."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Protocol

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from travel_planner.api.dependencies.auth import get_current_principal
from travel_planner.api.dependencies.database import get_database_session
from travel_planner.api.errors import PROBLEM_MEDIA_TYPE
from travel_planner.auth.security import CurrentPrincipal
from travel_planner.core.config import Settings
from travel_planner.main import create_app
from travel_planner.observability.runtime import ObservabilityState
from travel_planner.persistence import Base
from travel_planner.persistence.database import Database

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator, Mapping
    from pathlib import Path

    from fastapi import FastAPI

API_PREFIX = "/api/v1"
OWNER_SUBJECT = "cognito|owner-subject"
OTHER_SUBJECT = "cognito|other-subject"


class ResponseLike(Protocol):
    """Small response surface shared by the supported TestClient transports."""

    @property
    def status_code(self) -> int: ...

    @property
    def headers(self) -> Mapping[str, str]: ...

    def json(self) -> object: ...


@dataclass(slots=True)
class PrincipalState:
    """Mutable authentication state used to exercise ownership boundaries."""

    subject: str = OWNER_SUBJECT


@dataclass(frozen=True, slots=True)
class TripApiHarness:
    """HTTP client paired with the currently authenticated test subject."""

    client: TestClient
    principal: PrincipalState

    def authenticate_as(self, subject: str) -> None:
        """Switch the principal returned by the authentication override."""
        self.principal.subject = subject


@pytest.fixture
def trip_api(tmp_path: Path) -> Iterator[TripApiHarness]:
    """Serve the real Trip stack over a disposable async SQLite database."""
    database_path = tmp_path / "trip-api.sqlite3"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path}",
        poolclass=NullPool,
    )

    async def create_schema() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(create_schema())
    session_factory = async_sessionmaker(
        engine,
        autoflush=False,
        expire_on_commit=False,
    )
    principal = PrincipalState()
    app = create_app(Settings(environment="test"))

    async def database_session_override() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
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

    app.dependency_overrides[get_database_session] = database_session_override
    app.dependency_overrides[get_current_principal] = principal_override
    try:
        with TestClient(app) as client:
            yield TripApiHarness(client=client, principal=principal)
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def trip_payload(*, title: str = "Kyoto autumn trip") -> dict[str, object]:
    """Return one complete, deterministic Trip create request."""
    return {
        "title": title,
        "destination": "Kyoto, Japan",
        "destination_place_id": "places/kyoto",
        "start_date": "2026-10-10",
        "end_date": "2026-10-13",
        "budget": {"amount_minor": 300_000, "currency": "JPY"},
        "party": [
            {
                "age_group": "adult",
                "mobility_profile": "standard",
                "count": 2,
            }
        ],
        "preferences": [
            {
                "category": "culture",
                "value": "temples",
                "weight": 0.9,
                "hard_constraint": False,
            }
        ],
        "pace": "moderate",
        "timezone": "Asia/Tokyo",
        "special_requirements": "Avoid early departures",
    }


def create_trip(harness: TripApiHarness, *, title: str = "Kyoto autumn trip") -> dict[str, object]:
    """Create a Trip and return its decoded successful response."""
    response = harness.client.post(f"{API_PREFIX}/trips", json=trip_payload(title=title))
    assert response.status_code == HTTPStatus.CREATED
    body = response.json()
    assert isinstance(body, dict)
    return body


def assert_problem(response: ResponseLike, *, status: HTTPStatus, code: str) -> None:
    """Assert the stable RFC 9457 transport and application error contract."""
    assert response.status_code == status
    assert response.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = response.json()
    assert isinstance(body, dict)
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == f"urn:ai-travel-planner:problem:{code}"
    assert body["instance"].startswith(f"{API_PREFIX}/trips")
    assert body["request_id"] == response.headers["x-request-id"]
    assert body["trace_id"] == response.headers["x-trace-id"]


def test_trip_lifecycle_create_list_detail_patch_and_archive(trip_api: TripApiHarness) -> None:
    """The complete owner journey persists nested requirements and archive state."""
    created = create_trip(trip_api)
    trip_id = created["id"]
    assert created["status"] == "draft"
    assert created["revision"] == 1
    assert created["party_size"] == 2
    assert created["budget"] == {"amount_minor": 300_000, "currency": "JPY"}
    created_party = created["party"]
    created_preferences = created["preferences"]
    assert isinstance(created_party, list)
    assert isinstance(created_preferences, list)
    assert created_party[0]["age_group"] == "adult"
    assert created_preferences[0]["value"] == "temples"

    listed = trip_api.client.get(f"{API_PREFIX}/trips")
    assert listed.status_code == HTTPStatus.OK
    assert [item["id"] for item in listed.json()["items"]] == [trip_id]
    assert listed.json()["next_cursor"] is None

    detail = trip_api.client.get(f"{API_PREFIX}/trips/{trip_id}")
    assert detail.status_code == HTTPStatus.OK
    assert detail.json()["destination_place_id"] == "places/kyoto"

    updated = trip_api.client.patch(
        f"{API_PREFIX}/trips/{trip_id}",
        json={
            "revision": 1,
            "title": "Accessible Kyoto",
            "budget": {"amount_minor": 250_000, "currency": "JPY"},
            "party": [
                {
                    "age_group": "adult",
                    "mobility_profile": "standard",
                    "count": 1,
                },
                {
                    "age_group": "senior",
                    "mobility_profile": "limited-walking",
                    "count": 1,
                },
            ],
            "preferences": [
                {
                    "category": "accessibility",
                    "value": "frequent-rests",
                    "weight": 1.0,
                    "hard_constraint": True,
                }
            ],
            "pace": "slow",
            "special_requirements": "Keep walking segments short",
        },
    )
    assert updated.status_code == HTTPStatus.OK
    updated_body = updated.json()
    assert updated_body["revision"] == 2
    assert updated_body["title"] == "Accessible Kyoto"
    assert updated_body["budget"]["amount_minor"] == 250_000
    assert updated_body["pace"] == "slow"
    assert updated_body["party_size"] == 2
    assert {participant["age_group"] for participant in updated_body["party"]} == {
        "adult",
        "senior",
    }
    assert updated_body["preferences"][0]["hard_constraint"] is True

    archived = trip_api.client.delete(f"{API_PREFIX}/trips/{trip_id}")
    assert archived.status_code == HTTPStatus.NO_CONTENT
    assert archived.content == b""

    archived_detail = trip_api.client.get(f"{API_PREFIX}/trips/{trip_id}")
    assert archived_detail.status_code == HTTPStatus.OK
    assert archived_detail.json()["status"] == "archived"
    assert archived_detail.json()["revision"] == 3

    active_page = trip_api.client.get(f"{API_PREFIX}/trips")
    assert active_page.status_code == HTTPStatus.OK
    assert active_page.json()["items"] == []

    archived_page = trip_api.client.get(
        f"{API_PREFIX}/trips",
        params={"include_archived": "true"},
    )
    assert archived_page.status_code == HTTPStatus.OK
    assert [item["id"] for item in archived_page.json()["items"]] == [trip_id]

    rejected_patch = trip_api.client.patch(
        f"{API_PREFIX}/trips/{trip_id}",
        json={"revision": 3, "title": "Must not change"},
    )
    assert_problem(
        rejected_patch,
        status=HTTPStatus.CONFLICT,
        code="trip_archived",
    )


def test_stale_revision_returns_problem_details_without_mutating_trip(
    trip_api: TripApiHarness,
) -> None:
    """Optimistic concurrency rejects a stale patch and preserves the current state."""
    created = create_trip(trip_api)
    trip_id = created["id"]

    current = trip_api.client.patch(
        f"{API_PREFIX}/trips/{trip_id}",
        json={"revision": 1, "title": "Current title"},
    )
    assert current.status_code == HTTPStatus.OK
    assert current.json()["revision"] == 2

    stale = trip_api.client.patch(
        f"{API_PREFIX}/trips/{trip_id}",
        json={"revision": 1, "title": "Stale title"},
        headers={"x-request-id": "request-stale-revision"},
    )
    assert_problem(
        stale,
        status=HTTPStatus.CONFLICT,
        code="trip_revision_conflict",
    )
    assert stale.json()["request_id"] == "request-stale-revision"

    detail = trip_api.client.get(f"{API_PREFIX}/trips/{trip_id}")
    assert detail.status_code == HTTPStatus.OK
    assert detail.json()["title"] == "Current title"
    assert detail.json()["revision"] == 2


def test_cross_user_access_is_hidden_and_lists_are_isolated(trip_api: TripApiHarness) -> None:
    """GET, PATCH, DELETE, and list queries cannot reveal another owner's Trip."""
    created = create_trip(trip_api, title="Owner-only trip")
    trip_id = created["id"]

    trip_api.authenticate_as(OTHER_SUBJECT)
    hidden_get = trip_api.client.get(f"{API_PREFIX}/trips/{trip_id}")
    hidden_patch = trip_api.client.patch(
        f"{API_PREFIX}/trips/{trip_id}",
        json={"revision": 1, "title": "Cross-user mutation"},
    )
    hidden_delete = trip_api.client.delete(f"{API_PREFIX}/trips/{trip_id}")
    for response in (hidden_get, hidden_patch, hidden_delete):
        assert_problem(
            response,
            status=HTTPStatus.NOT_FOUND,
            code="trip_not_found",
        )

    other_page = trip_api.client.get(f"{API_PREFIX}/trips", params={"include_archived": "true"})
    assert other_page.status_code == HTTPStatus.OK
    assert other_page.json()["items"] == []

    trip_api.authenticate_as(OWNER_SUBJECT)
    owner_detail = trip_api.client.get(f"{API_PREFIX}/trips/{trip_id}")
    owner_page = trip_api.client.get(f"{API_PREFIX}/trips")
    assert owner_detail.status_code == HTTPStatus.OK
    assert owner_detail.json()["title"] == "Owner-only trip"
    assert [item["id"] for item in owner_page.json()["items"]] == [trip_id]


def test_trip_openapi_contract_exposes_stable_operations_security_and_schemas() -> None:
    """OpenAPI remains the generated-client source for all five Trip operations."""
    app = create_app(Settings(environment="test"))
    try:
        schema = app.openapi()
        trip_collection = schema["paths"][f"{API_PREFIX}/trips"]
        trip_resource = schema["paths"][f"{API_PREFIX}/trips/{{trip_id}}"]
        operations = {
            "create_trip": trip_collection["post"],
            "list_trips": trip_collection["get"],
            "get_trip": trip_resource["get"],
            "update_trip": trip_resource["patch"],
            "archive_trip": trip_resource["delete"],
        }

        assert {operation["operationId"] for operation in operations.values()} == set(operations)
        assert all(
            operation["security"] == [{"CognitoBearer": []}] for operation in operations.values()
        )
        assert schema["components"]["securitySchemes"]["CognitoBearer"] == {
            "type": "http",
            "description": "Amazon Cognito access token",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }

        assert trip_collection["post"]["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/TripCreate"
        }
        assert trip_resource["patch"]["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/TripUpdate"
        }
        assert trip_collection["post"]["responses"]["201"]["content"]["application/json"][
            "schema"
        ] == {"$ref": "#/components/schemas/TripResponse"}
        assert trip_collection["get"]["responses"]["200"]["content"]["application/json"][
            "schema"
        ] == {"$ref": "#/components/schemas/TripPage"}
        assert trip_resource["delete"]["responses"]["204"] == {"description": "Successful Response"}

        component_schemas = schema["components"]["schemas"]
        assert {
            "MoneyInput",
            "ParticipantAgeGroup",
            "ParticipantInput",
            "ParticipantResponse",
            "PreferenceInput",
            "PreferenceResponse",
            "TripCreate",
            "TripPace",
            "TripPage",
            "TripResponse",
            "TripStatus",
            "TripUpdate",
        } <= set(component_schemas)
        assert set(component_schemas["TripStatus"]["enum"]) == {"draft", "ready", "archived"}
        assert set(component_schemas["TripPace"]["enum"]) == {"slow", "moderate", "active"}
        assert {
            "id",
            "destination",
            "budget",
            "party",
            "preferences",
            "status",
            "revision",
            "created_at",
            "updated_at",
        } <= set(component_schemas["TripResponse"]["required"])

        for operation in operations.values():
            assert PROBLEM_MEDIA_TYPE in operation["responses"]["4XX"]["content"]
    finally:
        _dispose_unstarted_app(app)


def _dispose_unstarted_app(app: FastAPI) -> None:
    """Release create_app-owned resources when no TestClient lifespan ran."""
    database = getattr(app.state, "database", None)
    observability = getattr(app.state, "observability", None)
    assert isinstance(database, Database)
    assert isinstance(observability, ObservabilityState)
    asyncio.run(database.dispose())
    observability.tracer_provider.shutdown()
