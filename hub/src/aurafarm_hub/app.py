"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from aurafarm_sdk.ids import parse_id
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aurafarm_hub import __version__
from aurafarm_hub.activity import ActivityReader
from aurafarm_hub.api import (
    auth,
    backups,
    cases,
    checks,
    discovery,
    health,
    instances,
    logs,
    resources,
    runbooks,
    services,
    status,
    topology,
    users,
)
from aurafarm_hub.api.auth import STORE_FAILED
from aurafarm_hub.api.guard import guard
from aurafarm_hub.auth.throttle import HashSlots, Throttle
from aurafarm_hub.checks import MAX_CHECKS
from aurafarm_hub.config import LOOPBACK_NAMES, Settings, load_settings
from aurafarm_hub.inventory import Inventory, load_inventory
from aurafarm_hub.logs.feed import LogFeed
from aurafarm_hub.poller import Poller
from aurafarm_hub.registry import INSTANCES_FILE, Registry, instance_key
from aurafarm_hub.runbooks import MAX_RUNS, load_runbooks
from aurafarm_hub.start import remember_run
from aurafarm_hub.store import Store, StoreError
from aurafarm_hub.ui import UiRoute

_logger = logging.getLogger("aurafarm_hub.app")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the store and poll health; close both and the adapters, also after a failed start."""
    settings: Settings = app.state.settings
    registry: Registry = app.state.registry
    store: Store | None = None
    poller: Poller | None = None
    feed: LogFeed | None = None
    try:
        store = Store.open(settings.db_path)
        app.state.store = store
        remember_run(settings, app.state.run_id)
        feed = LogFeed(settings, app.state.inventory, registry.redact, store, registry.own_state())
        app.state.logs = feed
        feed.start()
        registry.attach_store(store, feed.events)
        if settings.poll_seconds > 0:
            poller = Poller(registry, float(settings.poll_seconds))
            app.state.poller = poller
            poller.start()
        yield
    finally:
        try:
            if poller is not None:
                await poller.stop()
            registry.detach_store()
            await registry.aclose()
        finally:
            try:
                if feed is not None:
                    # It waits for its threads, which must not hold up the event loop.
                    await asyncio.to_thread(feed.stop)
            finally:
                if store is not None:
                    store.close()
            app.state.logs = None
            app.state.store = None
            app.state.poller = None


def _printable(value: object) -> object:
    if isinstance(value, str):
        return value.encode("utf-8", "replace").decode("utf-8")
    return value


def _location(error: dict[str, Any]) -> list[object]:
    """Where the error is; the name of an unknown field was sent, so it is not repeated."""
    location = [_printable(part) for part in error["loc"]]
    if error["type"] == "extra_forbidden":
        location[-1] = "(unknown field)"
    return location


async def _invalid_request(request: Request, exc: Exception) -> JSONResponse:
    """A 422 naming the bad fields, without echoing what was sent."""
    assert isinstance(exc, RequestValidationError)
    errors = [
        {
            "loc": _location(error),
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]
    return JSONResponse({"detail": errors}, status_code=422)


async def _store_failed(request: Request, exc: Exception) -> JSONResponse:
    """A 503 for a database that is locked or broken; the reason goes to the log only."""
    _logger.warning("%s %s: %s", request.method, request.scope["path"], exc, exc_info=exc)
    return JSONResponse({"detail": STORE_FAILED}, status_code=503)


class _NoStore:
    """Mark every answer about users, sessions and logs, errors included, as not to be cached."""

    PATHS = ("/api/auth", "/api/users", "/api/logs")

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_marked(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        marked = scope["type"] == "http" and any(
            scope["path"] == path or scope["path"].startswith(path + "/") for path in self.PATHS
        )
        await self._app(scope, receive, send_marked if marked else send)


def _warn_about_unknown_instances(inventory: Inventory, registry: Registry) -> None:
    """Log every host and service whose adapter instance is missing: it never gets a health."""
    for kind, items in (("host", inventory.hosts), ("service", inventory.services)):
        for item in items:
            if item.entity is None:
                continue
            key = instance_key(*parse_id(item.entity)[:2])
            if key not in registry.instances:
                _logger.warning(
                    "%s %s has no health: %s is not in %s", kind, item.id, key, INSTANCES_FILE
                )


def _hide_demo_services(inventory: Inventory, settings: Settings) -> Inventory:
    """In live mode nothing of the demo folder is public: its services are invented."""
    demo = settings.repo_root / "inventory" / "demo"
    if (
        settings.mode != "live"
        or not inventory.public
        or settings.inventory_dir.resolve() != demo.resolve()
    ):
        return inventory
    _logger.warning(
        "live mode uses the demo inventory: its status.yaml is ignored, "
        "so the public status page shows nothing"
    )
    return inventory.model_copy(update={"public": []})


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the hub application, using ``settings`` or the environment."""
    settings = settings if settings is not None else load_settings()
    # The docs routes are not covered by the guard, so they exist on this machine only.
    docs = settings.host in LOOPBACK_NAMES and settings.public_origin is None
    app = FastAPI(
        title="AuraFarm hub",
        version=__version__,
        lifespan=_lifespan,
        dependencies=[Depends(guard)],
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings
    app.state.run_id = secrets.token_hex(8)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(StoreError, _store_failed)
    app.add_middleware(_NoStore)
    app.state.store = None
    app.state.logs = None
    app.state.poller = None
    app.state.check_slots = asyncio.Semaphore(MAX_CHECKS)
    app.state.throttle = Throttle()
    app.state.hash_slots = HashSlots()
    app.state.inventory = _hide_demo_services(load_inventory(settings.inventory_dir), settings)
    app.state.runbooks = load_runbooks(app.state.settings.runbooks_dir)
    app.state.run_slots = asyncio.Semaphore(MAX_RUNS)
    app.state.registry = Registry(app.state.settings)
    inventory = app.state.inventory
    app.state.registry.track(item.entity for item in (*inventory.hosts, *inventory.services))
    app.state.activity = ActivityReader(app.state.registry)
    _warn_about_unknown_instances(app.state.inventory, app.state.registry)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(services.router)
    app.include_router(topology.router)
    app.include_router(discovery.router)
    app.include_router(instances.router)
    app.include_router(resources.router)
    app.include_router(backups.router)
    app.include_router(cases.router)
    app.include_router(checks.router)
    app.include_router(runbooks.router)
    app.include_router(users.router)
    app.include_router(logs.router)
    app.include_router(status.router)
    # Last, and never for /api: the built UI needs no login, the login page is part of it.
    app.router.routes.append(UiRoute(settings.ui_dir))
    return app
