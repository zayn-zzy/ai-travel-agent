"""FastAPI application bootstrap."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry.sdk.trace.export import SpanExporter

from travel_planner import __version__
from travel_planner.api.errors import default_problem_responses, register_exception_handlers
from travel_planner.api.router import create_router
from travel_planner.api.routes.metrics import METRICS_PATH
from travel_planner.core.config import Settings, get_settings
from travel_planner.observability.http import HttpObservabilityMiddleware
from travel_planner.observability.runtime import create_observability
from travel_planner.persistence.database import Database


def create_app(
    settings: Settings | None = None,
    *,
    span_exporter: SpanExporter | None = None,
) -> FastAPI:
    """Create and configure an API application instance."""
    runtime_settings = settings if settings is not None else get_settings()
    observability = create_observability(runtime_settings, span_exporter=span_exporter)
    database = Database.from_settings(runtime_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            try:
                await database.dispose()
            finally:
                observability.tracer_provider.shutdown()

    application = FastAPI(
        title=runtime_settings.app_name,
        version=__version__,
        responses=default_problem_responses(),
        lifespan=lifespan,
    )
    application.state.settings = runtime_settings
    application.state.observability = observability
    application.state.database = database
    register_exception_handlers(application)
    application.include_router(
        create_router(
            runtime_settings.api_prefix,
            include_metrics=runtime_settings.metrics_endpoint_enabled,
        )
    )
    application.add_middleware(
        HttpObservabilityMiddleware,
        metrics=observability.metrics,
        tracer=observability.tracer,
        excluded_paths=(METRICS_PATH,) if runtime_settings.metrics_endpoint_enabled else (),
    )
    return application


app = create_app()
