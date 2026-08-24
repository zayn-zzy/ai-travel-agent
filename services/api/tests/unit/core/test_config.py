"""Unit tests for validated runtime settings."""

from typing import Literal

import pytest
from pydantic import SecretStr, ValidationError

from travel_planner.core.config import Settings


def test_settings_read_namespaced_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the service namespace is used for runtime overrides."""
    monkeypatch.setenv("TRAVEL_PLANNER_APP_NAME", "Test Travel API")
    monkeypatch.setenv("TRAVEL_PLANNER_SERVICE_NAME", "travel-planner-test-api")
    monkeypatch.setenv("TRAVEL_PLANNER_ENVIRONMENT", "test")
    monkeypatch.setenv(
        "TRAVEL_PLANNER_COGNITO_ISSUER",
        "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_TESTPOOL",
    )
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_AUDIENCE", "testpublicclientid")
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_JWKS_TIMEOUT_SECONDS", "1.25")
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_JWKS_CACHE_TTL_SECONDS", "120")
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_JWKS_REFRESH_COOLDOWN_SECONDS", "3")
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_JWKS_MAX_KEYS", "3")
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_CLOCK_SKEW_SECONDS", "15")
    monkeypatch.setenv("TRAVEL_PLANNER_COGNITO_MAX_TOKEN_LIFETIME_SECONDS", "1800")
    monkeypatch.setenv(
        "TRAVEL_PLANNER_DATABASE_URL",
        "postgresql://api:database-password@postgres:5432/travel",
    )
    monkeypatch.setenv("TRAVEL_PLANNER_DATABASE_POOL_SIZE", "7")
    monkeypatch.setenv("TRAVEL_PLANNER_DATABASE_MAX_OVERFLOW", "3")
    monkeypatch.setenv("TRAVEL_PLANNER_DATABASE_POOL_TIMEOUT_SECONDS", "4.5")
    monkeypatch.setenv("TRAVEL_PLANNER_DATABASE_POOL_RECYCLE_SECONDS", "900")
    monkeypatch.setenv("TRAVEL_PLANNER_REDIS_URL", "redis://:redis-password@redis:6379/1")
    monkeypatch.setenv("TRAVEL_PLANNER_READINESS_TIMEOUT_SECONDS", "1.5")
    monkeypatch.setenv("TRAVEL_PLANNER_METRICS_ENABLED", "false")

    settings = Settings()

    assert settings.app_name == "Test Travel API"
    assert settings.service_name == "travel-planner-test-api"
    assert settings.environment == "test"
    assert settings.cognito_audience == "testpublicclientid"
    assert settings.cognito_jwks_url == (
        "https://cognito-idp.ap-northeast-1.amazonaws.com/"
        "ap-northeast-1_TESTPOOL/.well-known/jwks.json"
    )
    assert settings.cognito_jwks_timeout_seconds == 1.25
    assert settings.cognito_jwks_cache_ttl_seconds == 120
    assert settings.cognito_jwks_refresh_cooldown_seconds == 3
    assert settings.cognito_jwks_max_keys == 3
    assert settings.cognito_clock_skew_seconds == 15
    assert settings.cognito_max_token_lifetime_seconds == 1800
    assert settings.database_url.get_secret_value().endswith("@postgres:5432/travel")
    assert settings.database_pool_size == 7
    assert settings.database_max_overflow == 3
    assert settings.database_pool_timeout_seconds == 4.5
    assert settings.database_pool_recycle_seconds == 900
    assert settings.redis_url.get_secret_value().endswith("@redis:6379/1")
    assert settings.readiness_timeout_seconds == 1.5
    assert settings.metrics_endpoint_enabled is False
    assert "database-password" not in repr(settings)
    assert "redis-password" not in repr(settings)


@pytest.mark.parametrize("api_prefix", ["api/v1", "/api/v1/"])
def test_settings_reject_invalid_api_prefix(api_prefix: str) -> None:
    """API prefixes must be absolute and omit a trailing slash."""
    with pytest.raises(ValidationError):
        Settings(api_prefix=api_prefix)


@pytest.mark.parametrize("service_name", ["Travel Planner", "api_1", "a", "api-"])
def test_settings_reject_invalid_service_name(service_name: str) -> None:
    """Telemetry service names remain safe and stable across log and trace backends."""
    with pytest.raises(ValidationError):
        Settings(service_name=service_name)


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


@pytest.mark.parametrize(
    ("field_name", "invalid_url"),
    [
        (
            "database_url",
            "postgresql://api:never-expose-this-secret@database:not-a-port/travel",
        ),
        (
            "redis_url",
            "redis://:never-expose-this-secret@redis:not-a-port/0",
        ),
    ],
)
def test_invalid_dependency_url_errors_mask_credentials(
    field_name: str,
    invalid_url: str,
) -> None:
    """Driver validation failures cannot echo dependency passwords into startup logs."""
    secret = "never-expose-this-secret"

    with pytest.raises(ValidationError) as captured:
        Settings.model_validate({field_name: invalid_url})

    assert secret not in str(captured.value)
    assert secret not in captured.value.json()


@pytest.mark.parametrize("timeout", [0, -1, 10.1])
def test_settings_reject_unsafe_readiness_timeout(timeout: float) -> None:
    """Probe timeouts remain positive and bounded."""
    with pytest.raises(ValidationError):
        Settings(readiness_timeout_seconds=timeout)


@pytest.mark.parametrize(
    "issuer",
    [
        "http://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_POOL",
        "https://example.com/ap-northeast-1_POOL",
        "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_POOL/",
    ],
)
def test_settings_reject_non_cognito_issuer(issuer: str) -> None:
    """JWKS discovery cannot be redirected to an arbitrary or insecure host."""
    with pytest.raises(ValidationError, match="AWS user-pool HTTPS URL"):
        Settings(cognito_issuer=issuer, cognito_audience="testclientid")


def test_settings_reject_partial_cognito_configuration() -> None:
    """An issuer or audience can never silently operate without its peer."""
    with pytest.raises(ValidationError, match="configured together"):
        Settings(
            cognito_issuer=(
                "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_TESTPOOL"
            )
        )


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("cognito_jwks_timeout_seconds", 0),
        ("cognito_jwks_timeout_seconds", 5.1),
        ("cognito_jwks_cache_ttl_seconds", 29),
        ("cognito_jwks_cache_ttl_seconds", 3601),
        ("cognito_jwks_refresh_cooldown_seconds", 0.9),
        ("cognito_jwks_refresh_cooldown_seconds", 61),
        ("cognito_jwks_max_keys", 0),
        ("cognito_jwks_max_keys", 9),
        ("cognito_clock_skew_seconds", -1),
        ("cognito_clock_skew_seconds", 121),
        ("cognito_max_token_lifetime_seconds", 299),
        ("cognito_max_token_lifetime_seconds", 3601),
    ],
)
def test_settings_reject_unsafe_cognito_limits(
    field_name: str,
    value: int | float,
) -> None:
    """Network, cache, clock, and token-lifetime policy remains bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("database_pool_size", 0),
        ("database_pool_size", 21),
        ("database_max_overflow", -1),
        ("database_max_overflow", 21),
        ("database_pool_timeout_seconds", 0),
        ("database_pool_timeout_seconds", 30.1),
        ("database_pool_recycle_seconds", 29),
        ("database_pool_recycle_seconds", 3601),
    ],
)
def test_settings_reject_unsafe_database_pool_values(
    field_name: str,
    value: int | float,
) -> None:
    """Per-process pool capacity and wait times remain explicitly bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_settings_reject_public_local_urls(environment: str) -> None:
    """A deployed process cannot silently retain committed local credentials."""
    with pytest.raises(ValidationError, match="non-local dependency URLs"):
        if environment == "staging":
            Settings(environment="staging")
        else:
            Settings(environment="production")


def test_metrics_default_off_when_deployed_and_require_explicit_opt_in() -> None:
    """A deployed service cannot expose the scrape endpoint by default."""
    database_url = SecretStr("postgresql://api:password@postgres:5432/travel")
    redis_url = SecretStr("redis://:password@redis:6379/0")
    cognito_issuer = "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_PRODUCTION"

    defaults = Settings(
        environment="production",
        database_url=database_url,
        redis_url=redis_url,
        cognito_issuer=cognito_issuer,
        cognito_audience="productionpublicclientid",
    )
    opted_in = Settings(
        environment="production",
        database_url=database_url,
        redis_url=redis_url,
        metrics_enabled=True,
        cognito_issuer=cognito_issuer,
        cognito_audience="productionpublicclientid",
    )

    assert defaults.metrics_endpoint_enabled is False
    assert opted_in.metrics_endpoint_enabled is True


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_settings_require_real_cognito_configuration(
    environment: Literal["staging", "production"],
) -> None:
    """There is no deployed-environment switch that bypasses Cognito validation."""
    with pytest.raises(ValidationError, match="non-placeholder Cognito settings"):
        Settings(
            environment=environment,
            database_url=SecretStr("postgresql://api:password@postgres:5432/travel"),
            redis_url=SecretStr("redis://:password@redis:6379/0"),
        )
