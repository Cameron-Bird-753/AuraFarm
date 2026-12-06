"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from aurafarm_hub import __version__
from aurafarm_hub.api import health
from aurafarm_hub.config import Settings, load_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the hub application, using ``settings`` or the environment."""
    app = FastAPI(title="AuraFarm hub", version=__version__)
    app.state.settings = settings if settings is not None else load_settings()
    app.include_router(health.router)
    return app
