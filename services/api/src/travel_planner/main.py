"""FastAPI application bootstrap."""

from fastapi import FastAPI

from travel_planner import __version__
from travel_planner.api.router import router
from travel_planner.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure an API application instance."""
    runtime_settings = settings or get_settings()
    application = FastAPI(
        title=runtime_settings.app_name,
        version=__version__,
    )
    application.state.settings = runtime_settings
    application.include_router(router)
    return application


app = create_app()
