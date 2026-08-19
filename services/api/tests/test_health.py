"""Smoke tests for the API process health contract."""

from fastapi.testclient import TestClient

from travel_planner.core.config import Settings
from travel_planner.main import create_app


def test_liveness_endpoint() -> None:
    """The process reports a stable liveness payload."""
    with TestClient(create_app(Settings(environment="test"))) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_endpoint() -> None:
    """The dependency-free skeleton is ready to accept requests."""
    with TestClient(create_app(Settings(environment="test"))) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {}}


def test_health_routes_are_in_openapi_contract() -> None:
    """Both health endpoints remain visible in the generated API contract."""
    schema = create_app(Settings(environment="test")).openapi()

    assert "/health/live" in schema["paths"]
    assert "/health/ready" in schema["paths"]
