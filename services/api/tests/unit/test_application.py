"""Unit tests for the FastAPI application factory."""

from travel_planner import __version__
from travel_planner.core.config import Settings
from travel_planner.main import create_app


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


def test_health_routes_stay_outside_versioned_business_api() -> None:
    """Process probes are stable even when the business prefix changes."""
    app = create_app(Settings(api_prefix="/internal/v2", environment="test"))
    paths = app.openapi()["paths"]

    assert "/health/live" in paths
    assert "/health/ready" in paths
    assert "/internal/v2/health/live" not in paths
