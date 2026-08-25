"""Environment-backed service configuration."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import ClassVar, Literal

from pydantic import (
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_DATABASE_URL = (
    "postgresql://travel_planner:local_postgres_change_me@127.0.0.1:5432/travel_planner"
)
LOCAL_REDIS_URL = "redis://:local_redis_change_me@127.0.0.1:6379/0"
LOCAL_COGNITO_ISSUER = "https://cognito-idp.ap-northeast-1.amazonaws.com/ap-northeast-1_LOCALTEST"
LOCAL_COGNITO_AUDIENCE = "localpublicappclientid"
_COGNITO_ISSUER_PATTERN = re.compile(
    r"^https://cognito-idp\.[a-z0-9-]+\.amazonaws\.com/[A-Za-z0-9_-]{1,128}$"
)
_COGNITO_AUDIENCE_PATTERN = re.compile(r"^[A-Za-z0-9]{1,128}$")


class Settings(BaseSettings):
    """Validated runtime settings populated from environment variables."""

    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(
        env_prefix="TRAVEL_PLANNER_",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_name: str = "AI Travel Planner API"
    service_name: str = Field(
        default="travel-planner-api",
        pattern=r"^[a-z][a-z0-9-]{1,62}[a-z0-9]$",
    )
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    metrics_enabled: bool | None = None
    api_prefix: str = Field(default="/api/v1", pattern=r"^/.*[^/]$")
    cognito_issuer: str | None = None
    cognito_audience: str | None = None
    cognito_jwks_timeout_seconds: float = Field(default=2.0, gt=0, le=5)
    cognito_jwks_cache_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    cognito_jwks_refresh_cooldown_seconds: float = Field(default=5.0, ge=1, le=60)
    cognito_jwks_max_keys: int = Field(default=4, ge=1, le=8)
    cognito_clock_skew_seconds: int = Field(default=30, ge=0, le=120)
    cognito_max_token_lifetime_seconds: int = Field(default=3600, ge=300, le=3600)
    google_maps_api_key: SecretStr | None = None
    geocoding_timeout_seconds: float = Field(default=3.0, gt=0, le=10)
    geocoding_cache_ttl_seconds: int = Field(default=300, ge=30, le=2_592_000)
    geocoding_rate_limit_requests: int = Field(default=50, ge=1, le=1_000)
    geocoding_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3_600)
    geocoding_rate_limit_burst: int = Field(default=5, ge=1, le=100)
    geocoding_redis_timeout_seconds: float = Field(default=0.5, gt=0, le=2)
    places_timeout_seconds: float = Field(default=3.0, gt=0, le=10)
    places_freshness_seconds: int = Field(default=300, ge=30, le=86_400)
    places_negative_freshness_seconds: int = Field(default=60, ge=30, le=3_600)
    places_rate_limit_requests: int = Field(default=60, ge=1, le=1_000)
    places_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3_600)
    places_rate_limit_burst: int = Field(default=5, ge=1, le=100)
    places_redis_timeout_seconds: float = Field(default=0.5, gt=0, le=2)
    open_meteo_api_key: SecretStr | None = None
    weather_timeout_seconds: float = Field(default=5.0, gt=0, le=15)
    weather_forecast_horizon_days: int = Field(default=16, ge=1, le=16)
    weather_forecast_cache_ttl_seconds: int = Field(default=1_800, ge=30, le=86_400)
    weather_climate_cache_ttl_seconds: int = Field(
        default=2_592_000,
        ge=86_400,
        le=31_536_000,
    )
    weather_negative_cache_ttl_seconds: int = Field(default=300, ge=30, le=3_600)
    weather_rate_limit_requests: int = Field(default=300, ge=1, le=1_000)
    weather_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3_600)
    # Open-Meteo bills each started 14-day block as one API call. A legal
    # 31-day contract request therefore needs room for three atomic tokens.
    weather_rate_limit_burst: int = Field(default=10, ge=3, le=100)
    weather_redis_timeout_seconds: float = Field(default=0.5, gt=0, le=2)
    routing_timeout_seconds: float = Field(default=5.0, gt=0, le=15)
    routing_result_freshness_seconds: int = Field(default=300, ge=30, le=3_600)
    routing_max_elements_per_http_call: int = Field(default=100, ge=1, le=100)
    routing_rate_limit_elements: int = Field(default=1_000, ge=1, le=1_000)
    routing_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3_600)
    routing_rate_limit_burst_elements: int = Field(default=100, ge=1, le=100)
    routing_redis_timeout_seconds: float = Field(default=0.5, gt=0, le=2)
    openai_api_key: SecretStr | None = None
    agent_model: str = Field(
        default="gpt-5.4-mini-2026-03-17",
        pattern=r"^[a-z0-9][a-z0-9.-]{1,127}$",
    )
    agent_max_turns: int = Field(default=4, ge=1, le=12)
    agent_max_total_tokens: int = Field(default=120_000, ge=1_000, le=500_000)
    agent_max_output_tokens_per_call: int = Field(default=8_000, ge=256, le=32_000)
    agent_max_cost_microusd: int = Field(default=500_000, ge=1_000, le=10_000_000)
    agent_input_cost_microusd_per_million_tokens: int = Field(
        default=750_000,
        ge=0,
        le=100_000_000,
    )
    agent_output_cost_microusd_per_million_tokens: int = Field(
        default=4_500_000,
        ge=0,
        le=100_000_000,
    )
    # A legal 31-day Trip needs one route matrix per day in addition to
    # geocoding/search/weather/capability calls. Eighty covers one bounded retry
    # of that worst-case path while remaining a hard per-job ceiling.
    agent_max_tool_calls: int = Field(default=80, ge=1, le=100)
    agent_tool_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    agent_wall_clock_timeout_seconds: float = Field(default=120.0, gt=1, le=600)
    agent_provider_max_attempts: int = Field(default=2, ge=1, le=2)
    agent_critic_repair_attempts: int = Field(default=2, ge=0, le=3)
    agent_sdk_tracing_enabled: bool = False
    planning_job_max_attempts: int = Field(default=2, ge=1, le=5)
    planning_job_lease_seconds: int = Field(default=180, ge=30, le=900)
    planning_worker_poll_seconds: float = Field(default=2.0, gt=0, le=30)
    planning_sse_poll_seconds: float = Field(default=0.25, gt=0, le=5)
    planning_sse_heartbeat_seconds: float = Field(default=15.0, ge=1, le=30)
    planning_sse_max_connection_seconds: float = Field(default=60.0, ge=5, le=300)
    database_url: SecretStr = Field(default=SecretStr(LOCAL_DATABASE_URL))
    database_pool_size: int = Field(default=5, ge=1, le=20)
    database_max_overflow: int = Field(default=5, ge=0, le=20)
    database_pool_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    database_pool_recycle_seconds: int = Field(default=1800, ge=30, le=3600)
    redis_url: SecretStr = Field(default=SecretStr(LOCAL_REDIS_URL))
    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=10)

    @property
    def metrics_endpoint_enabled(self) -> bool:
        """Default metrics on locally and off in deployed environments."""
        if self.metrics_enabled is not None:
            return self.metrics_enabled
        return self.environment in {"development", "test"}

    @property
    def cognito_jwks_url(self) -> str | None:
        """Return the fixed Cognito JWKS endpoint derived from the trusted issuer."""
        if self.cognito_issuer is None:
            return None
        return f"{self.cognito_issuer}/.well-known/jwks.json"

    @model_validator(mode="before")
    @classmethod
    def mask_dependency_url_inputs(cls, data: object) -> object:
        """Wrap raw URL strings before any validator can include them in errors."""
        if not isinstance(data, dict):
            return data
        masked_data = dict(data)
        for field_name in (
            "database_url",
            "redis_url",
            "google_maps_api_key",
            "open_meteo_api_key",
            "openai_api_key",
        ):
            value = masked_data.get(field_name)
            if isinstance(value, str):
                masked_data[field_name] = SecretStr(value)
        return masked_data

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        """Require a PostgreSQL-compatible URL while retaining secret masking."""
        try:
            dsn = TypeAdapter(PostgresDsn).validate_python(value.get_secret_value())
        except ValidationError:
            raise ValueError("database URL must be a valid PostgreSQL DSN") from None
        if dsn.scheme not in {"postgres", "postgresql"}:
            raise ValueError("database URL must use the postgres or postgresql scheme")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: SecretStr) -> SecretStr:
        """Require a Redis-compatible URL while retaining secret masking."""
        try:
            TypeAdapter(RedisDsn).validate_python(value.get_secret_value())
        except ValidationError:
            raise ValueError("redis URL must be a valid Redis DSN") from None
        return value

    @field_validator("cognito_issuer")
    @classmethod
    def validate_cognito_issuer(cls, value: str | None) -> str | None:
        """Allow only HTTPS Amazon Cognito user-pool issuers."""
        if value is not None and _COGNITO_ISSUER_PATTERN.fullmatch(value) is None:
            raise ValueError("Cognito issuer must be an AWS user-pool HTTPS URL")
        return value

    @field_validator("cognito_audience")
    @classmethod
    def validate_cognito_audience(cls, value: str | None) -> str | None:
        """Require the public Cognito app-client identifier grammar."""
        if value is not None and _COGNITO_AUDIENCE_PATTERN.fullmatch(value) is None:
            raise ValueError("Cognito audience must be an app-client identifier")
        return value

    @field_validator("google_maps_api_key")
    @classmethod
    def validate_google_maps_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        """Reject empty, control-bearing, or unexpectedly sized provider keys."""
        if value is None:
            return None
        raw_value = value.get_secret_value()
        if not 20 <= len(raw_value) <= 255 or any(ord(character) < 33 for character in raw_value):
            raise ValueError("Google Maps API key has an invalid format")
        return value

    @field_validator("open_meteo_api_key")
    @classmethod
    def validate_open_meteo_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        """Reject empty or control-bearing commercial weather credentials."""
        if value is None:
            return None
        raw_value = value.get_secret_value()
        if not 8 <= len(raw_value) <= 255 or any(ord(character) < 33 for character in raw_value):
            raise ValueError("Open-Meteo API key has an invalid format")
        return value

    @field_validator("openai_api_key")
    @classmethod
    def validate_openai_api_key(cls, value: SecretStr | None) -> SecretStr | None:
        """Reject empty, control-bearing, or unexpectedly sized model credentials."""
        if value is None:
            return None
        raw_value = value.get_secret_value()
        if not 20 <= len(raw_value) <= 255 or any(ord(character) < 33 for character in raw_value):
            raise ValueError("OpenAI API key has an invalid format")
        return value

    @model_validator(mode="after")
    def reject_local_urls_in_deployed_environments(self) -> Settings:
        """Prevent public local placeholders from reaching deployed environments."""
        if self.environment in {"staging", "production"} and (
            self.database_url.get_secret_value() == LOCAL_DATABASE_URL
            or self.redis_url.get_secret_value() == LOCAL_REDIS_URL
        ):
            raise ValueError("staging and production require non-local dependency URLs")
        return self

    @model_validator(mode="after")
    def require_complete_cognito_configuration(self) -> Settings:
        """Fail closed when Cognito is partial, absent, or placeholder-only in deployment."""
        if (self.cognito_issuer is None) != (self.cognito_audience is None):
            raise ValueError("Cognito issuer and audience must be configured together")
        if self.cognito_jwks_refresh_cooldown_seconds > self.cognito_jwks_cache_ttl_seconds:
            raise ValueError("Cognito JWKS refresh cooldown cannot exceed its cache TTL")
        if self.environment in {"staging", "production"} and (
            self.cognito_issuer is None
            or self.cognito_audience is None
            or self.cognito_issuer == LOCAL_COGNITO_ISSUER
            or self.cognito_audience == LOCAL_COGNITO_AUDIENCE
        ):
            raise ValueError("staging and production require non-placeholder Cognito settings")
        return self

    @model_validator(mode="after")
    def validate_geocoding_rate_policy(self) -> Settings:
        """Burst capacity cannot exceed the configured whole-window budget."""
        if self.geocoding_rate_limit_burst > self.geocoding_rate_limit_requests:
            raise ValueError("geocoding rate-limit burst cannot exceed requests per window")
        return self

    @model_validator(mode="after")
    def validate_places_rate_policy(self) -> Settings:
        """Each Places method uses a bucket that respects the same bounded policy."""
        if self.places_rate_limit_burst > self.places_rate_limit_requests:
            raise ValueError("places rate-limit burst cannot exceed requests per window")
        return self

    @model_validator(mode="after")
    def validate_weather_rate_policy(self) -> Settings:
        """Forecast and climate buckets share one bounded admission policy."""
        if self.weather_rate_limit_burst > self.weather_rate_limit_requests:
            raise ValueError("weather rate-limit burst cannot exceed requests per window")
        return self

    @model_validator(mode="after")
    def validate_routing_rate_policy(self) -> Settings:
        """One matrix tile and its element cost must fit the local burst budget."""
        if self.routing_rate_limit_burst_elements > self.routing_rate_limit_elements:
            raise ValueError("routing rate-limit burst cannot exceed elements per window")
        if self.routing_max_elements_per_http_call > self.routing_rate_limit_burst_elements:
            raise ValueError("routing HTTP batch cannot exceed rate-limit burst elements")
        return self

    @model_validator(mode="after")
    def validate_planning_lease_policy(self) -> Settings:
        """Prevent a live bounded Agent run from being reclaimed by another worker."""
        if self.planning_job_lease_seconds <= self.agent_wall_clock_timeout_seconds:
            raise ValueError("planning job lease must exceed the Agent wall-clock limit")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide validated settings instance."""
    return Settings()
