"""Executable database-queue worker composition shell.

Run with ``python -m travel_planner.jobs.worker``. The Agent/provider resource
composition root is injected through ``TRAVEL_PLANNER_WORKER_FACTORY`` as
``package.module:create_runtime``. Its callable receives keyword arguments
``settings`` and ``database`` and returns a ``PlanningRuntime`` (or awaitable).
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
from importlib import import_module
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

import anyio

from travel_planner.core.config import Settings, get_settings
from travel_planner.jobs.runner import PlanningJobWorker, PlanningRuntime
from travel_planner.observability.runtime import create_observability
from travel_planner.persistence.database import Database

if TYPE_CHECKING:
    from collections.abc import Callable

_FACTORY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,254}:[A-Za-z_][A-Za-z0-9_]{0,63}$")
_WORKER_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


async def run_worker(
    *,
    settings: Settings,
    database: Database,
    runtime: PlanningRuntime,
    worker_id: str,
    poll_seconds: float | None = None,
) -> None:
    """Poll the authoritative PostgreSQL queue until process cancellation."""
    effective_poll_seconds = (
        settings.planning_worker_poll_seconds if poll_seconds is None else poll_seconds
    )
    if _WORKER_ID_PATTERN.fullmatch(worker_id) is None:
        raise ValueError("worker ID contains unsupported characters")
    if not 0.05 <= effective_poll_seconds <= 60:
        raise ValueError("worker poll interval must be between 0.05 and 60 seconds")
    observability = create_observability(settings)
    worker = PlanningJobWorker(
        database=database,
        settings=settings,
        observability=observability,
        runtime=runtime,
        worker_id=worker_id,
    )
    try:
        while True:
            claimed = await worker.run_once()
            if not claimed:
                await anyio.sleep(effective_poll_seconds)
    finally:
        observability.tracer_provider.shutdown()


async def _main() -> None:
    settings = get_settings()
    database = Database.from_settings(settings)
    runtime: PlanningRuntime | None = None
    try:
        runtime = await _load_runtime(settings=settings, database=database)
        worker_id = os.getenv("TRAVEL_PLANNER_WORKER_ID") or f"worker-{uuid4().hex[:12]}"
        await run_worker(
            settings=settings,
            database=database,
            runtime=runtime,
            worker_id=worker_id,
            poll_seconds=settings.planning_worker_poll_seconds,
        )
    finally:
        if runtime is not None:
            closer = getattr(runtime, "aclose", None)
            if callable(closer):
                result = closer()
                if inspect.isawaitable(result):
                    await result
        await database.dispose()


async def _load_runtime(*, settings: Settings, database: Database) -> PlanningRuntime:
    factory_path = os.getenv("TRAVEL_PLANNER_WORKER_FACTORY")
    if factory_path is None or _FACTORY_PATTERN.fullmatch(factory_path) is None:
        raise RuntimeError("TRAVEL_PLANNER_WORKER_FACTORY must be a module:callable path")
    module_name, attribute_name = factory_path.split(":", maxsplit=1)
    factory = getattr(import_module(module_name), attribute_name, None)
    if not callable(factory):
        raise RuntimeError("configured planning worker factory is not callable")
    callable_factory = cast("Callable[..., Any]", factory)
    runtime = callable_factory(settings=settings, database=database)
    if inspect.isawaitable(runtime):
        runtime = await runtime
    if not callable(getattr(runtime, "execute", None)):
        raise RuntimeError("planning worker factory returned an invalid runtime")
    return cast("PlanningRuntime", runtime)


def main() -> None:
    """Synchronous console boundary used by Python's module runner."""
    asyncio.run(_main())


if __name__ == "__main__":  # pragma: no cover - exercised by deployment smoke checks
    main()


__all__ = ["main", "run_worker"]
