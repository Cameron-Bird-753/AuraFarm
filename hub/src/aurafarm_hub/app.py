"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from aurafarm_hub import __version__
from aurafarm_hub.api import cases, discovery, health, instances, resources, services, topology
from aurafarm_hub.api.guard import write_guard
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.inventory import load_inventory
from aurafarm_hub.poller import Poller
from aurafarm_hub.registry import Registry
from aurafarm_hub.store import Store


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the store, poll health in the background and close both on shutdown."""
    settings: Settings = app.state.settings
    registry: Registry = app.state.registry
    store = Store.open(settings.db_path)
    app.state.store = store
    registry.attach_store(store)
    poller = Poller(registry, float(settings.poll_seconds)) if settings.poll_seconds > 0 else None
    app.state.poller = poller
    if poller is not None:
        poller.start()
    try:
        yield
    finally:
        if poller is not None:
            await poller.stop()
        registry.detach_store()
        store.close()
        app.state.store = None
        app.state.poller = None


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the hub application, using ``settings`` or the environment."""
    app = FastAPI(
        title="AuraFarm hub",
        version=__version__,
        lifespan=_lifespan,
        dependencies=[Depends(write_guard)],
    )
    app.state.settings = settings if settings is not None else load_settings()
    app.state.store = None
    app.state.poller = None
    app.state.inventory = load_inventory(app.state.settings.inventory_dir)
    app.state.registry = Registry(app.state.settings)
    app.include_router(health.router)
    app.include_router(services.router)
    app.include_router(topology.router)
    app.include_router(discovery.router)
    app.include_router(instances.router)
    app.include_router(resources.router)
    app.include_router(cases.router)
    return app
