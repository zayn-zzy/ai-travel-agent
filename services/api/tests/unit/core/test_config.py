"""Unit tests for validated runtime settings."""

import pytest
from pydantic import SecretStr, ValidationError

from travel_planner.core.config import Settings


def test_settings_read_namespaced_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the service namespace is used for runtime overrides."""
    monkeypatch.setenv("TRAVEL_PLANNER_APP_NAME", "Test Travel API")
    monkeypatch.setenv("TRAVEL_PLANNER_ENVIRONMENT", "test")
    monkeypatch.setenv(
        "TRAVEL_PLANNER_DATABASE_URL",
        "postgresql://api:database-password@postgres:5432/travel",
    )
    monkeypatch.setenv("TRAVEL_PLANNER_REDIS_URL", "redis://:redis-password@redis:6379/1")
    monkeypatch.setenv("TRAVEL_PLANNER_READINESS_TIMEOUT_SECONDS", "1.5")

    settings = Settings()

    assert settings.app_name == "Test Travel API"
    assert settings.environment == "test"
    assert settings.database_url.get_secret_value().endswith("@postgres:5432/travel")
    assert settings.redis_url.get_secret_value().endswith("@redis:6379/1")
    assert settings.readiness_timeout_seconds == 1.5
    assert "database-password" not in repr(settings)
    assert "redis-password" not in repr(settings)


@pytest.mark.parametrize("api_prefix", ["api/v1", "/api/v1/"])
def test_settings_reject_invalid_api_prefix(api_prefix: str) -> None:
    """API prefixes must be absolute and omit a trailing slash."""
    with pytest.raises(ValidationError):
        Settings(api_prefix=api_prefix)


@pytest.mark.parametrize(
    ("field_name", "invalid_url"),
    [
        ("database_url", "mysql://user:password@database/travel"),
        ("database_url", "postgresql+asyncpg://user:password@database/travel"),
        ("redis_url", "http://redis:6379/0"),
    ],
)
def test_settings_reject_invalid_dependency_urls(field_name: str, invalid_url: str) -> None:
    """Dependency URLs must use the driver families expected by probes."""
    with pytest.raises(ValidationError):
        if field_name == "database_url":
            Settings(database_url=SecretStr(invalid_url))
        else:
            Settings(redis_url=SecretStr(invalid_url))


@pytest.mark.parametrize("timeout", [0, -1, 10.1])
def test_settings_reject_unsafe_readiness_timeout(timeout: float) -> None:
    """Probe timeouts remain positive and bounded."""
    with pytest.raises(ValidationError):
        Settings(readiness_timeout_seconds=timeout)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_settings_reject_public_local_urls(environment: str) -> None:
    """A deployed process cannot silently retain committed local credentials."""
    with pytest.raises(ValidationError, match="non-local dependency URLs"):
        if environment == "staging":
            Settings(environment="staging")
        else:
            Settings(environment="production")
