"""Unit tests for the FastAPI application factory."""

import asyncio
from typing import get_args
from unittest.mock import AsyncMock, patch

from fastapi.params import Depends as DependsParameter
from pydantic import SecretStr

from travel_planner import __version__
from travel_planner.api.dependencies.database import DatabaseSession, get_database_session
from travel_planner.core.config import Settings
from travel_planner.main import create_app
from travel_planner.observability.runtime import ObservabilityState
from travel_planner.persistence.database import Database


def test_create_app_uses_explicit_settings() -> None:
    """The factory applies caller-provided settings without global leakage."""
    settings = Settings(
        app_name="Test Travel API",
        api_prefix="/internal/v2",
        environment="test",
    )

    app = create_app(settings)

    assert app.title == "Test Travel API"
    assert app.version == __version__
    assert app.state.settings is settings
    assert isinstance(app.state.observability, ObservabilityState)
    assert isinstance(app.state.database, Database)


def test_health_routes_stay_outside_versioned_business_api() -> None:
    """Process probes are stable even when the business prefix changes."""
    app = create_app(Settings(api_prefix="/internal/v2", environment="test"))
    paths = app.openapi()["paths"]

    assert "/health/live" in paths
    assert "/health/ready" in paths
    assert "/metrics" not in paths
    assert "/internal/v2/health/live" not in paths
    live_responses = paths["/health/live"]["get"]["responses"]
    assert "application/problem+json" in live_responses["500"]["content"]


def test_deployed_app_does_not_register_metrics_by_default() -> None:
    """The scrape endpoint requires an explicit deployed-environment opt-in."""
    settings = Settings(
        environment="production",
        cognito_issuer=(
            "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_PRODUCTION"
        ),
        cognito_audience="productionpublicclientid",
        database_url=SecretStr("postgresql://api:password@postgres:5432/travel"),
        redis_url=SecretStr("redis://:password@redis:6379/0"),
    )

    app = create_app(settings)

    assert all(getattr(route, "path", None) != "/metrics" for route in app.routes)


def test_application_lifespan_shuts_down_tracing_provider() -> None:
    """The API lifecycle releases its database pool and tracing provider."""
    app = create_app(Settings(environment="test"))
    observability = app.state.observability
    database = app.state.database
    assert isinstance(observability, ObservabilityState)
    assert isinstance(database, Database)

    async def exercise_lifespan() -> None:
        with (
            patch.object(database, "dispose", new_callable=AsyncMock) as dispose,
            patch.object(observability.tracer_provider, "shutdown") as shutdown,
        ):
            async with app.router.lifespan_context(app):
                dispose.assert_not_awaited()
                shutdown.assert_not_called()
            dispose.assert_awaited_once_with()
            shutdown.assert_called_once_with()

    try:
        asyncio.run(exercise_lifespan())
    finally:
        observability.tracer_provider.shutdown()


def test_database_session_dependency_finishes_before_response_is_sent() -> None:
    """Commit errors remain inside FastAPI's response-capable error boundary."""
    dependency = get_args(DatabaseSession)[1]

    assert isinstance(dependency, DependsParameter)
    assert dependency.dependency is get_database_session
    assert dependency.scope == "function"
