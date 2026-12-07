"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from aurafarm_hub import __version__
from aurafarm_hub.api import health, services, topology
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.inventory import load_inventory
from aurafarm_hub.registry import Registry
from aurafarm_hub.store import Store


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the store for the app's lifetime and close it on shutdown."""
    settings: Settings = app.state.settings
    store = Store.open(settings.db_path)
    app.state.store = store
    try:
        yield
    finally:
        store.close()
        app.state.store = None


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the hub application, using ``settings`` or the environment."""
    app = FastAPI(title="AuraFarm hub", version=__version__, lifespan=_lifespan)
    app.state.settings = settings if settings is not None else load_settings()
    app.state.store = None
    app.state.inventory = load_inventory(app.state.settings.inventory_dir)
    app.state.registry = Registry(app.state.settings)
    app.include_router(health.router)
    app.include_router(services.router)
    app.include_router(topology.router)
    return app
