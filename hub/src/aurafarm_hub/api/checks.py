"""``POST /api/checks``: run one diagnostic check on an inventory service."""

from __future__ import annotations

from datetime import UTC, datetime
from time import monotonic
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aurafarm_hub.checks import Kind, TargetError, demo_result, probe, resolve_target
from aurafarm_hub.inventory import Inventory

router = APIRouter()


class CheckRequest(BaseModel):
    """Body of ``POST /api/checks``. There is deliberately no address field."""

    model_config = ConfigDict(extra="forbid")

    kind: Kind
    service: str = Field(max_length=200)
    port: int | None = Field(default=None, ge=1, le=65535)


@router.post("/api/checks")
async def run_check(body: CheckRequest, request: Request) -> dict[str, Any]:
    """Run the check; in demo mode no probe leaves the machine."""
    inventory: Inventory = request.app.state.inventory
    try:
        service = inventory.service(body.service)
    except KeyError:
        raise HTTPException(status_code=404, detail="unknown service") from None
    try:
        target = resolve_target(inventory, service, body.kind, body.port)
    except TargetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    async with request.app.state.check_slots:
        started = monotonic()
        checked_at = datetime.now(UTC)
        if request.app.state.settings.mode == "demo":
            outcome, detail = demo_result(body.kind, service.id, target.port)
        else:
            outcome, detail = await probe(target, checked_at.timestamp())
        duration_ms = round((monotonic() - started) * 1000)
    return {
        "kind": body.kind,
        "service": service.id,
        "port": target.port,
        "outcome": outcome,
        "detail": detail,
        "duration_ms": duration_ms,
        "checked_at": checked_at.isoformat(),
    }
