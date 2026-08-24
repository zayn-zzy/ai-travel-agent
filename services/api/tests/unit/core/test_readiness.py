"""Unit tests for bounded, concurrent infrastructure readiness probes."""

import asyncio
import logging
from typing import cast
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from travel_planner.api.schemas.health import ReadinessStatus
from travel_planner.core import readiness
from travel_planner.core.config import Settings
from travel_planner.persistence.database import Database


@pytest.mark.parametrize(
    ("postgresql_status", "redis_status"),
    [
        ("ready", "ready"),
        ("not_ready", "ready"),
        ("ready", "not_ready"),
        ("not_ready", "not_ready"),
    ],
)
def test_collect_readiness_checks_preserves_each_dependency_status(
    monkeypatch: pytest.MonkeyPatch,
    postgresql_status: ReadinessStatus,
    redis_status: ReadinessStatus,
) -> None:
    """The aggregate result never drops or disguises a required dependency."""
    database = cast("Database", MagicMock(spec=Database))

    async def postgresql_probe(
        received_database: Database,
        timeout_seconds: float,
    ) -> ReadinessStatus:
        assert received_database is database
        assert timeout_seconds == 2.0
        return postgresql_status

    async def redis_probe(settings: Settings) -> ReadinessStatus:
        assert settings.environment == "test"
        return redis_status

    monkeypatch.setattr(readiness, "check_postgresql", postgresql_probe)
    monkeypatch.setattr(readiness, "check_redis", redis_probe)

    checks = asyncio.run(readiness.collect_readiness_checks(Settings(environment="test"), database))

    assert checks == {"postgresql": postgresql_status, "redis": redis_status}


def test_collect_readiness_checks_runs_probes_concurrently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A slow dependency does not delay starting the other dependency probe."""
    database = cast("Database", MagicMock(spec=Database))

    async def exercise() -> dict[str, ReadinessStatus]:
        both_started = asyncio.Event()
        started: set[str] = set()

        async def wait_for_peer(name: str) -> ReadinessStatus:
            started.add(name)
            if len(started) == 2:
                both_started.set()
            await both_started.wait()
            return "ready"

        async def postgresql_probe(
            received_database: Database,
            timeout_seconds: float,
        ) -> ReadinessStatus:
            assert received_database is database
            assert timeout_seconds == 2.0
            return await wait_for_peer("postgresql")

        async def redis_probe(settings: Settings) -> ReadinessStatus:
            return await wait_for_peer("redis")

        monkeypatch.setattr(readiness, "check_postgresql", postgresql_probe)
        monkeypatch.setattr(readiness, "check_redis", redis_probe)
        return await asyncio.wait_for(
            readiness.collect_readiness_checks(Settings(environment="test"), database),
            timeout=0.25,
        )

    assert asyncio.run(exercise()) == {"postgresql": "ready", "redis": "ready"}


def test_postgresql_probe_timeout_becomes_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stalled database is bounded and mapped to the public status."""

    database = cast("Database", MagicMock(spec=Database))

    async def stalled_probe(received_database: Database) -> None:
        assert received_database is database
        await asyncio.Event().wait()

    monkeypatch.setattr(readiness, "_probe_postgresql", stalled_probe)
    assert asyncio.run(readiness.check_postgresql(database, 0.01)) == "not_ready"


def test_redis_probe_error_is_sanitized(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Driver errors do not leak credentials into logs or health results."""
    secret = "never-log-this-password"

    async def failed_probe(redis_url: str) -> None:
        raise RuntimeError(f"connection failed for {redis_url}; password={secret}")

    monkeypatch.setattr(readiness, "_probe_redis", failed_probe)
    settings = Settings(
        environment="test",
        redis_url=SecretStr(f"redis://:{secret}@127.0.0.1:6379/0"),
    )

    with caplog.at_level(logging.WARNING):
        status = asyncio.run(readiness.check_redis(settings))

    assert status == "not_ready"
    assert secret not in caplog.text
    assert settings.redis_url.get_secret_value() not in caplog.text
