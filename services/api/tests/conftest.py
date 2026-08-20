"""Shared pytest fixtures for the API service."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from travel_planner.api.dependencies.health import get_readiness_checks
from travel_planner.api.schemas.health import ReadinessChecks
from travel_planner.core.config import Settings
from travel_planner.main import create_app


@pytest.fixture
def app() -> FastAPI:
    """Create an isolated application for each test."""
    return create_app(Settings(environment="test"))


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """Serve the application with deterministic, infrastructure-free readiness."""

    async def available_checks() -> ReadinessChecks:
        return {"postgresql": "ready", "redis": "ready"}

    app.dependency_overrides[get_readiness_checks] = available_checks
    with TestClient(app) as test_client:
        yield test_client
