"""Bounded probes for infrastructure required by the API process."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import psycopg
from redis.asyncio import Redis

from travel_planner.api.schemas.health import ReadinessChecks, ReadinessStatus
from travel_planner.core.config import Settings

logger = logging.getLogger(__name__)

Probe = Callable[[], Awaitable[None]]


async def _probe_postgresql(database_url: str) -> None:
    """Open a short-lived connection and confirm the PostGIS extension works."""
    async with (
        await psycopg.AsyncConnection.connect(database_url, autocommit=True) as connection,
        connection.cursor() as cursor,
    ):
        await cursor.execute("SELECT PostGIS_Version()")


async def _probe_redis(redis_url: str) -> None:
    """Open a short-lived client and require an authenticated PING response."""
    client = Redis.from_url(redis_url, decode_responses=True)
    try:
        pong = await client.ping()
        if pong is not True:
            raise RuntimeError("Redis returned an unexpected PING response")
    finally:
        await client.aclose()


async def _run_probe(name: str, probe: Probe, timeout_seconds: float) -> ReadinessStatus:
    """Map a bounded dependency probe to the public readiness status."""
    try:
        await asyncio.wait_for(probe(), timeout=timeout_seconds)
    except Exception as error:
        # Health responses and logs intentionally omit exception text because drivers
        # may include connection details in it. CancelledError is not an Exception.
        logger.warning("%s readiness probe failed (%s)", name, type(error).__name__)
        return "not_ready"
    return "ready"


async def check_postgresql(settings: Settings) -> ReadinessStatus:
    """Check PostgreSQL/PostGIS using the configured bounded timeout."""
    database_url = settings.database_url.get_secret_value()
    return await _run_probe(
        "postgresql",
        lambda: _probe_postgresql(database_url),
        settings.readiness_timeout_seconds,
    )


async def check_redis(settings: Settings) -> ReadinessStatus:
    """Check Redis using the configured bounded timeout."""
    redis_url = settings.redis_url.get_secret_value()
    return await _run_probe(
        "redis",
        lambda: _probe_redis(redis_url),
        settings.readiness_timeout_seconds,
    )


async def collect_readiness_checks(settings: Settings) -> ReadinessChecks:
    """Run required infrastructure probes concurrently."""
    postgresql_status, redis_status = await asyncio.gather(
        check_postgresql(settings),
        check_redis(settings),
    )
    return {
        "postgresql": postgresql_status,
        "redis": redis_status,
    }
