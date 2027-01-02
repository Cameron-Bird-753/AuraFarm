"""The public status page: the one look at the lab without login.

See ``docs/architecture/auth-spec.md`` section 8. It answers with the names an admin
wrote in ``status.yaml`` and up or down, and nothing else from the hub.
"""

from __future__ import annotations

from aurafarm_sdk.models import Health, HealthStatus
from fastapi import APIRouter, Request

from aurafarm_hub.inventory import Inventory
from aurafarm_hub.registry import Registry

router = APIRouter()


def _state(health: Health | None) -> str:
    """``up``, ``down``, or ``unknown`` without a health source. Problems are not public."""
    if health is None:
        return "unknown"
    return "down" if health.status is HealthStatus.DOWN else "up"


@router.get("/api/status")
async def public_status(request: Request) -> dict[str, list[dict[str, str]]]:
    """Return the chosen services in the order of the file; none while this is off."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    shown = inventory.public
    healths = await registry.entity_healths(
        inventory.service(item.service).entity for item in shown
    )
    return {
        "services": [
            {"name": item.name, "status": _state(health)}
            for item, health in zip(shown, healths, strict=True)
        ]
    }
