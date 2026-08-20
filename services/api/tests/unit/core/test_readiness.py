"""Unit tests for bounded, concurrent infrastructure readiness probes."""

import asyncio
import logging

import pytest
from pydantic import SecretStr

from travel_planner.api.schemas.health import ReadinessStatus
from travel_planner.core import readiness
from travel_planner.core.config import Settings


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

    async def postgresql_probe(settings: Settings) -> ReadinessStatus:
        assert settings.environment == "test"
        return postgresql_status

    async def redis_probe(settings: Settings) -> ReadinessStatus:
        assert settings.environment == "test"
        return redis_status

    monkeypatch.setattr(readiness, "check_postgresql", postgresql_probe)
    monkeypatch.setattr(readiness, "check_redis", redis_probe)

    checks = asyncio.run(readiness.collect_readiness_checks(Settings(environment="test")))

    assert checks == {"postgresql": postgresql_status, "redis": redis_status}


def test_collect_readiness_checks_runs_probes_concurrently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A slow dependency does not delay starting the other dependency probe."""

    async def exercise() -> dict[str, ReadinessStatus]:
        both_started = asyncio.Event()
        started: set[str] = set()

        async def wait_for_peer(name: str) -> ReadinessStatus:
            started.add(name)
            if len(started) == 2:
                both_started.set()
            await both_started.wait()
            return "ready"

        async def postgresql_probe(settings: Settings) -> ReadinessStatus:
            return await wait_for_peer("postgresql")

        async def redis_probe(settings: Settings) -> ReadinessStatus:
            return await wait_for_peer("redis")

        monkeypatch.setattr(readiness, "check_postgresql", postgresql_probe)
        monkeypatch.setattr(readiness, "check_redis", redis_probe)
        return await asyncio.wait_for(
            readiness.collect_readiness_checks(Settings(environment="test")),
            timeout=0.25,
        )

    assert asyncio.run(exercise()) == {"postgresql": "ready", "redis": "ready"}


def test_postgresql_probe_timeout_becomes_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stalled database is bounded and mapped to the public status."""

    async def stalled_probe(database_url: str) -> None:
        assert database_url.startswith("postgresql://")
        await asyncio.Event().wait()

    monkeypatch.setattr(readiness, "_probe_postgresql", stalled_probe)
    settings = Settings(environment="test", readiness_timeout_seconds=0.01)

    assert asyncio.run(readiness.check_postgresql(settings)) == "not_ready"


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
