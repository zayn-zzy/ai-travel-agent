"""Environment-backed service configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import ClassVar, Literal

from pydantic import (
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_DATABASE_URL = (
    "postgresql://travel_planner:local_postgres_change_me@127.0.0.1:5432/travel_planner"
)
LOCAL_REDIS_URL = "redis://:local_redis_change_me@127.0.0.1:6379/0"


class Settings(BaseSettings):
    """Validated runtime settings populated from environment variables."""

    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(
        env_prefix="TRAVEL_PLANNER_",
        extra="ignore",
    )

    app_name: str = "AI Travel Planner API"
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    api_prefix: str = Field(default="/api/v1", pattern=r"^/.*[^/]$")
    database_url: SecretStr = Field(default=SecretStr(LOCAL_DATABASE_URL))
    redis_url: SecretStr = Field(default=SecretStr(LOCAL_REDIS_URL))
    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=10)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        """Require a PostgreSQL-compatible URL while retaining secret masking."""
        dsn = TypeAdapter(PostgresDsn).validate_python(value.get_secret_value())
        if dsn.scheme not in {"postgres", "postgresql"}:
            raise ValueError("database URL must use the postgres or postgresql scheme")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: SecretStr) -> SecretStr:
        """Require a Redis-compatible URL while retaining secret masking."""
        TypeAdapter(RedisDsn).validate_python(value.get_secret_value())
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


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide validated settings instance."""
    return Settings()
