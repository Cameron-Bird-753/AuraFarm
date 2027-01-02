"""The mocklab FastAPI app: answers requests from recorded HTTP fixtures."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

FaultMode = Literal["ok", "slow", "down", "error", "auth"]

#: Every fault mode, in the order the docs list them.
FAULT_MODES: tuple[str, ...] = ("ok", "slow", "down", "error", "auth")

#: Cookie a Frigate-style ``POST /api/login`` fixture sets.
LOGIN_COOKIE = ("frigate_token", "mocklab")

_FixtureKey = tuple[str, str, frozenset[tuple[str, str]]]


class FaultBody(BaseModel):
    """Body of ``PUT /_mocklab/fault``."""

    model_config = ConfigDict(extra="forbid")

    mode: FaultMode


#: Number fields that are points in time, in seconds since 1970.
TIME_FIELDS = frozenset({"starttime", "endtime", "ctime", "next-run"})


def shift_times(data: Any, seconds: int) -> Any:
    """Return a copy of ``data`` with every :data:`TIME_FIELDS` number moved by ``seconds``."""
    if isinstance(data, list):
        return [shift_times(item, seconds) for item in data]
    if not isinstance(data, dict):
        return data
    return {
        key: value + seconds
        if key in TIME_FIELDS and isinstance(value, int)
        else shift_times(value, seconds)
        for key, value in data.items()
    }


def load_fixtures(
    fixture_dir: Path, *, now: float | None = None
) -> dict[_FixtureKey, tuple[int, Any]]:
    """Read every ``*.json`` fixture file (hub-live-spec section 3) in ``fixture_dir``.

    A fixture with a ``clock`` says what time it was when it was made. With ``now`` its
    times are moved by the difference, so last night's backup stays last night's.
    """
    if not fixture_dir.is_dir():
        raise FileNotFoundError(f"fixture folder not found: {fixture_dir}")
    fixtures: dict[_FixtureKey, tuple[int, Any]] = {}
    for path in sorted(fixture_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        method = str(data["method"]).upper()
        query = frozenset((str(k), str(v)) for k, v in (data.get("query") or {}).items())
        body = data["body"]
        if now is not None and "clock" in data:
            body = shift_times(body, int(now) - int(data["clock"]))
        fixtures[(method, str(data["path"]), query)] = (int(data["status"]), body)
    return fixtures


def create_app(
    fixture_dir: Path, *, slow_seconds: float = 3.0, now: float | None = None
) -> FastAPI:
    """Build the fake server for one adapter instance's fixture folder.

    ``/_mocklab/*`` routes are registered first and never collide with fixture
    paths. One catch-all route matches on the raw request path (so ``/api/``
    keeps its slash and nothing is redirected).
    """
    fixtures = load_fixtures(fixture_dir, now=now)
    app = FastAPI(title="mocklab", docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False
    app.state.fault = "ok"

    @app.get("/_mocklab/fault")
    async def get_fault() -> dict[str, str]:
        return {"mode": app.state.fault}

    @app.put("/_mocklab/fault")
    async def put_fault(body: FaultBody) -> dict[str, str]:
        app.state.fault = body.mode
        return {"mode": body.mode}

    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"],
        include_in_schema=False,
    )
    async def replay(request: Request) -> Response:
        fault = app.state.fault
        if fault == "down":
            return JSONResponse({"error": "mocklab fault: down"}, status_code=503)
        if fault == "error":
            return JSONResponse({"error": "mocklab fault: error"}, status_code=500)
        if fault == "auth":
            return JSONResponse({"error": "mocklab fault: auth"}, status_code=401)
        if fault == "slow":
            await asyncio.sleep(slow_seconds)
        key = (
            request.method,
            request.url.path,
            frozenset(request.query_params.multi_items()),
        )
        match = fixtures.get(key)
        if match is None and request.method == "HEAD":
            match = fixtures.get(("GET", key[1], key[2]))
        if match is None:
            return JSONResponse({"error": "no fixture"}, status_code=404)
        status, body = match
        response = JSONResponse(body, status_code=status)
        if request.method == "POST" and request.url.path == "/api/login":
            response.set_cookie(LOGIN_COOKIE[0], LOGIN_COOKIE[1])
        return response

    return app
