"""Health endpoint."""

from __future__ import annotations

from typing import Any

from aurafarm_sdk import CONTRACT_VERSION
from fastapi import APIRouter, Request

from aurafarm_hub import __version__

router = APIRouter()


@router.get("/api/health")
def health(request: Request) -> dict[str, Any]:
    """Report that the hub is up, plus its version, mode, contract and a random id of this run."""
    settings = request.app.state.settings
    return {
        "status": "ok",
        "version": __version__,
        "mode": settings.mode,
        "contract": CONTRACT_VERSION,
        "run": request.app.state.run_id,
    }
