"""The configured adapter instances and their latest health.

See ``docs/architecture/hub-api-spec.md`` section 1. Only manifest facts and
health status are returned: never config values, addresses or secret names.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from aurafarm_hub.registry import Registry, ask_each

router = APIRouter()


async def _row(registry: Registry, key: str) -> dict[str, Any]:
    manifest = registry.manifest(key)
    health = await registry.health(key)
    adapter_id, _, instance = key.partition(":")
    return {
        "key": key,
        "adapter": adapter_id,
        "adapter_name": manifest.name,
        "instance": instance,
        "version": manifest.version,
        "category": list(manifest.category),
        "capabilities": [capability.value for capability in manifest.capabilities],
        "health": health.model_dump(mode="json", include={"status", "reason", "checked_at"}),
    }


@router.get("/api/instances")
async def list_instances(request: Request) -> list[dict[str, Any]]:
    """Return one row per adapter instance, sorted by key."""
    registry: Registry = request.app.state.registry
    rows = await ask_each(lambda key: _row(registry, key), sorted(registry.instances))
    return list(rows.values())
