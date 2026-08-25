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
    google_maps_api_key = "test-google-maps-key-0123456789"
    monkeypatch.setenv("TRAVEL_PLANNER_GOOGLE_MAPS_API_KEY", google_maps_api_key)
    monkeypatch.setenv("TRAVEL_PLANNER_GEOCODING_TIMEOUT_SECONDS", "2.5")
    monkeypatch.setenv("TRAVEL_PLANNER_GEOCODING_CACHE_TTL_SECONDS", "600")
    monkeypatch.setenv("TRAVEL_PLANNER_GEOCODING_RATE_LIMIT_REQUESTS", "40")
    monkeypatch.setenv("TRAVEL_PLANNER_GEOCODING_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv("TRAVEL_PLANNER_GEOCODING_RATE_LIMIT_BURST", "4")
    monkeypatch.setenv("TRAVEL_PLANNER_GEOCODING_REDIS_TIMEOUT_SECONDS", "0.75")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_TIMEOUT_SECONDS", "2.75")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_FRESHNESS_SECONDS", "450")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_NEGATIVE_FRESHNESS_SECONDS", "90")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_RATE_LIMIT_REQUESTS", "45")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_RATE_LIMIT_BURST", "3")
    monkeypatch.setenv("TRAVEL_PLANNER_PLACES_REDIS_TIMEOUT_SECONDS", "0.65")
    open_meteo_api_key = "test-open-meteo-key-0123456789"
    monkeypatch.setenv("TRAVEL_PLANNER_OPEN_METEO_API_KEY", open_meteo_api_key)
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_TIMEOUT_SECONDS", "4.5")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_FORECAST_HORIZON_DAYS", "15")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_FORECAST_CACHE_TTL_SECONDS", "900")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_CLIMATE_CACHE_TTL_SECONDS", "864000")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_NEGATIVE_CACHE_TTL_SECONDS", "120")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_RATE_LIMIT_REQUESTS", "200")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_RATE_LIMIT_BURST", "8")
    monkeypatch.setenv("TRAVEL_PLANNER_WEATHER_REDIS_TIMEOUT_SECONDS", "0.7")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_TIMEOUT_SECONDS", "4.25")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_RESULT_FRESHNESS_SECONDS", "240")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_MAX_ELEMENTS_PER_HTTP_CALL", "50")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_RATE_LIMIT_ELEMENTS", "800")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_RATE_LIMIT_WINDOW_SECONDS", "30")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_RATE_LIMIT_BURST_ELEMENTS", "60")
    monkeypatch.setenv("TRAVEL_PLANNER_ROUTING_REDIS_TIMEOUT_SECONDS", "0.8")
    openai_api_key = "test-openai-project-key-0123456789"
    monkeypatch.setenv("TRAVEL_PLANNER_OPENAI_API_KEY", openai_api_key)
    monkeypatch.setenv("TRAVEL_PLANNER_AGENT_MODEL", "gpt-5.4-mini-2026-03-17")
    monkeypatch.setenv("TRAVEL_PLANNER_AGENT_MAX_TURNS", "5")
    monkeypatch.setenv("TRAVEL_PLANNER_AGENT_MAX_TOTAL_TOKENS", "90000")
    monkeypatch.setenv("TRAVEL_PLANNER_AGENT_MAX_TOOL_CALLS", "18")
    monkeypatch.setenv("TRAVEL_PLANNER_AGENT_SDK_TRACING_ENABLED", "false")
    monkeypatch.setenv("TRAVEL_PLANNER_PLANNING_JOB_LEASE_SECONDS", "150")
    monkeypatch.setenv("TRAVEL_PLANNER_PLANNING_SSE_HEARTBEAT_SECONDS", "10")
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
    assert settings.google_maps_api_key is not None
    assert settings.google_maps_api_key.get_secret_value() == google_maps_api_key
    assert settings.geocoding_timeout_seconds == 2.5
    assert settings.geocoding_cache_ttl_seconds == 600
    assert settings.geocoding_rate_limit_requests == 40
    assert settings.geocoding_rate_limit_window_seconds == 30
    assert settings.geocoding_rate_limit_burst == 4
    assert settings.geocoding_redis_timeout_seconds == 0.75
    assert settings.places_timeout_seconds == 2.75
    assert settings.places_freshness_seconds == 450
    assert settings.places_negative_freshness_seconds == 90
    assert settings.places_rate_limit_requests == 45
    assert settings.places_rate_limit_window_seconds == 30
    assert settings.places_rate_limit_burst == 3
    assert settings.places_redis_timeout_seconds == 0.65
    assert settings.open_meteo_api_key is not None
    assert settings.open_meteo_api_key.get_secret_value() == open_meteo_api_key
    assert settings.weather_timeout_seconds == 4.5
    assert settings.weather_forecast_horizon_days == 15
    assert settings.weather_forecast_cache_ttl_seconds == 900
    assert settings.weather_climate_cache_ttl_seconds == 864_000
    assert settings.weather_negative_cache_ttl_seconds == 120
    assert settings.weather_rate_limit_requests == 200
    assert settings.weather_rate_limit_window_seconds == 30
    assert settings.weather_rate_limit_burst == 8
    assert settings.weather_redis_timeout_seconds == 0.7
    assert settings.routing_timeout_seconds == 4.25
    assert settings.routing_result_freshness_seconds == 240
    assert settings.routing_max_elements_per_http_call == 50
    assert settings.routing_rate_limit_elements == 800
    assert settings.routing_rate_limit_window_seconds == 30
    assert settings.routing_rate_limit_burst_elements == 60
    assert settings.routing_redis_timeout_seconds == 0.8
    assert settings.openai_api_key is not None
    assert settings.openai_api_key.get_secret_value() == openai_api_key
    assert settings.agent_model == "gpt-5.4-mini-2026-03-17"
    assert settings.agent_max_turns == 5
    assert settings.agent_max_total_tokens == 90_000
    assert settings.agent_max_tool_calls == 18
    assert settings.agent_sdk_tracing_enabled is False
    assert settings.planning_job_lease_seconds == 150
    assert settings.planning_sse_heartbeat_seconds == 10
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
    assert google_maps_api_key not in repr(settings)
    assert open_meteo_api_key not in repr(settings)
    assert openai_api_key not in repr(settings)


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
        ("geocoding_timeout_seconds", 0),
        ("geocoding_timeout_seconds", 10.1),
        ("geocoding_cache_ttl_seconds", 29),
        ("geocoding_cache_ttl_seconds", 2_592_001),
        ("geocoding_rate_limit_requests", 0),
        ("geocoding_rate_limit_requests", 1_001),
        ("geocoding_rate_limit_window_seconds", 0),
        ("geocoding_rate_limit_window_seconds", 3_601),
        ("geocoding_rate_limit_burst", 0),
        ("geocoding_rate_limit_burst", 101),
        ("geocoding_redis_timeout_seconds", 0),
        ("geocoding_redis_timeout_seconds", 2.1),
    ],
)
def test_settings_reject_unsafe_geocoding_limits(
    field_name: str,
    value: int | float,
) -> None:
    """Provider time, cache, and quota controls remain explicitly bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


def test_settings_reject_invalid_geocoding_secrets_without_disclosure() -> None:
    """Provider-key validation errors never disclose the rejected secret."""
    for invalid_key in ("", "too-short", "valid-length-but-has-space 123"):
        with pytest.raises(ValidationError, match="API key") as captured:
            Settings.model_validate({"google_maps_api_key": invalid_key})

        if invalid_key:
            assert invalid_key not in str(captured.value)
            assert invalid_key not in captured.value.json()


def test_settings_reject_geocoding_burst_above_window_budget() -> None:
    """A burst cannot spend more tokens than the configured whole-window quota."""
    with pytest.raises(ValidationError, match="cannot exceed"):
        Settings(geocoding_rate_limit_requests=4, geocoding_rate_limit_burst=5)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("places_timeout_seconds", 0),
        ("places_timeout_seconds", 10.1),
        ("places_freshness_seconds", 29),
        ("places_freshness_seconds", 86_401),
        ("places_negative_freshness_seconds", 29),
        ("places_negative_freshness_seconds", 3_601),
        ("places_rate_limit_requests", 0),
        ("places_rate_limit_requests", 1_001),
        ("places_rate_limit_window_seconds", 0),
        ("places_rate_limit_window_seconds", 3_601),
        ("places_rate_limit_burst", 0),
        ("places_rate_limit_burst", 101),
        ("places_redis_timeout_seconds", 0),
        ("places_redis_timeout_seconds", 2.1),
    ],
)
def test_settings_reject_unsafe_places_limits(
    field_name: str,
    value: int | float,
) -> None:
    """Places time, freshness, quota, and Redis policies remain bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


def test_settings_reject_places_burst_above_window_budget() -> None:
    """Each Places method bucket cannot overspend its whole-window quota."""
    with pytest.raises(ValidationError, match="cannot exceed"):
        Settings(places_rate_limit_requests=4, places_rate_limit_burst=5)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("weather_timeout_seconds", 0),
        ("weather_timeout_seconds", 15.1),
        ("weather_forecast_horizon_days", 0),
        ("weather_forecast_horizon_days", 17),
        ("weather_forecast_cache_ttl_seconds", 29),
        ("weather_forecast_cache_ttl_seconds", 86_401),
        ("weather_climate_cache_ttl_seconds", 86_399),
        ("weather_climate_cache_ttl_seconds", 31_536_001),
        ("weather_negative_cache_ttl_seconds", 29),
        ("weather_negative_cache_ttl_seconds", 3_601),
        ("weather_rate_limit_requests", 0),
        ("weather_rate_limit_requests", 1_001),
        ("weather_rate_limit_window_seconds", 0),
        ("weather_rate_limit_window_seconds", 3_601),
        ("weather_rate_limit_burst", 0),
        ("weather_rate_limit_burst", 2),
        ("weather_rate_limit_burst", 101),
        ("weather_redis_timeout_seconds", 0),
        ("weather_redis_timeout_seconds", 2.1),
    ],
)
def test_settings_reject_unsafe_weather_limits(
    field_name: str,
    value: int | float,
) -> None:
    """Weather time, cache, quota, and Redis policies remain bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


def test_settings_reject_invalid_weather_secrets_without_disclosure() -> None:
    """Commercial weather credentials are always masked in startup failures."""
    for invalid_key in ("", "short", "valid-key-with-space 123"):
        with pytest.raises(ValidationError, match="Open-Meteo API key") as captured:
            Settings.model_validate({"open_meteo_api_key": invalid_key})

        if invalid_key:
            assert invalid_key not in str(captured.value)
            assert invalid_key not in captured.value.json()


def test_settings_reject_weather_burst_above_window_budget() -> None:
    """Each weather method bucket stays inside the configured window budget."""
    with pytest.raises(ValidationError, match="cannot exceed"):
        Settings(weather_rate_limit_requests=4, weather_rate_limit_burst=5)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("routing_timeout_seconds", 0),
        ("routing_timeout_seconds", 15.1),
        ("routing_result_freshness_seconds", 29),
        ("routing_result_freshness_seconds", 3_601),
        ("routing_max_elements_per_http_call", 0),
        ("routing_max_elements_per_http_call", 101),
        ("routing_rate_limit_elements", 0),
        ("routing_rate_limit_elements", 1_001),
        ("routing_rate_limit_window_seconds", 0),
        ("routing_rate_limit_window_seconds", 3_601),
        ("routing_rate_limit_burst_elements", 0),
        ("routing_rate_limit_burst_elements", 101),
        ("routing_redis_timeout_seconds", 0),
        ("routing_redis_timeout_seconds", 2.1),
    ],
)
def test_settings_reject_unsafe_routing_limits(
    field_name: str,
    value: int | float,
) -> None:
    """Route batching, freshness, quota, and Redis policies remain bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


def test_settings_reject_routing_batch_or_burst_policy_mismatch() -> None:
    """A tile can never require more tokens than one local burst can admit."""
    with pytest.raises(ValidationError, match="cannot exceed"):
        Settings(routing_rate_limit_elements=9, routing_rate_limit_burst_elements=10)
    with pytest.raises(ValidationError, match="batch cannot exceed"):
        Settings(
            routing_max_elements_per_http_call=51,
            routing_rate_limit_burst_elements=50,
        )


def test_settings_reject_invalid_openai_secret_without_disclosure() -> None:
    """Model credentials remain masked even when startup validation rejects them."""
    invalid_key = "valid-length-openai key with-space"
    with pytest.raises(ValidationError, match="OpenAI API key") as captured:
        Settings.model_validate({"openai_api_key": invalid_key})

    assert invalid_key not in str(captured.value)
    assert invalid_key not in captured.value.json()


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("agent_max_turns", 0),
        ("agent_max_turns", 13),
        ("agent_max_total_tokens", 999),
        ("agent_max_output_tokens_per_call", 255),
        ("agent_max_cost_microusd", 999),
        ("agent_max_tool_calls", 0),
        ("agent_tool_timeout_seconds", 30.1),
        ("agent_wall_clock_timeout_seconds", 601),
        ("agent_provider_max_attempts", 3),
        ("agent_critic_repair_attempts", 4),
        ("planning_job_max_attempts", 0),
        ("planning_job_lease_seconds", 29),
        ("planning_worker_poll_seconds", 30.1),
        ("planning_sse_heartbeat_seconds", 31),
        ("planning_sse_max_connection_seconds", 301),
    ],
)
def test_settings_reject_unsafe_agent_and_job_limits(
    field_name: str,
    value: int | float,
) -> None:
    """Model spend, execution, retry, lease, and stream limits stay bounded."""
    with pytest.raises(ValidationError):
        Settings.model_validate({field_name: value})


def test_settings_require_job_lease_to_outlive_agent_wall_clock() -> None:
    """At-least-once recovery cannot reclaim a still-running bounded Agent call."""
    with pytest.raises(ValidationError, match="lease must exceed"):
        Settings(
            agent_wall_clock_timeout_seconds=120,
            planning_job_lease_seconds=120,
        )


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
