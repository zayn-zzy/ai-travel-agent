"""Integration tests for the API process health contract."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from travel_planner.api.dependencies.health import get_readiness_checks
from travel_planner.api.schemas.health import ReadinessChecks


def test_liveness_endpoint(client: TestClient) -> None:
    """The process reports a stable liveness payload."""
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_liveness_never_calls_dependency_probes(app: FastAPI) -> None:
    """Dependency failures cannot turn a live process into a liveness failure."""

    async def unexpected_checks() -> ReadinessChecks:
        raise AssertionError("liveness must not resolve readiness dependencies")

    app.dependency_overrides[get_readiness_checks] = unexpected_checks

    with TestClient(app) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_endpoint_reports_required_dependencies(client: TestClient) -> None:
    """All required dependencies are present in a successful response."""
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"postgresql": "ready", "redis": "ready"},
    }


def test_readiness_endpoint_reports_available_dependency(app: FastAPI) -> None:
    """Configured dependencies are included in a successful readiness response."""

    async def available_checks() -> ReadinessChecks:
        return {"postgresql": "ready", "redis": "ready"}

    app.dependency_overrides[get_readiness_checks] = available_checks

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"postgresql": "ready", "redis": "ready"},
    }


def test_readiness_endpoint_reports_unavailable_dependency(app: FastAPI) -> None:
    """An unavailable required dependency makes the process unready."""

    async def unavailable_checks() -> ReadinessChecks:
        return {"postgresql": "ready", "redis": "not_ready"}

    app.dependency_overrides[get_readiness_checks] = unavailable_checks

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"postgresql": "ready", "redis": "not_ready"},
    }


def test_readiness_endpoint_rejects_missing_required_check(app: FastAPI) -> None:
    """A partial or empty probe result can never make readiness falsely green."""

    async def partial_checks() -> ReadinessChecks:
        return {"postgresql": "ready"}

    app.dependency_overrides[get_readiness_checks] = partial_checks

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"postgresql": "ready"},
    }


def test_health_routes_are_in_openapi_contract(app: FastAPI) -> None:
    """Health endpoints and readiness failure remain visible in OpenAPI."""
    schema = app.openapi()

    assert "/health/live" in schema["paths"]
    assert "/health/ready" in schema["paths"]
    assert "503" in schema["paths"]["/health/ready"]["get"]["responses"]
