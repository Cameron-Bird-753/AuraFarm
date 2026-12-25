"""Service endpoints: inventory services joined with adapter health.

See ``docs/architecture/hub-foundation-spec.md`` section 5. A service's health
is the health of the adapter instance that owns ``service.entity``; a service
without an entity has ``health: null``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from aurafarm_sdk.ids import parse_id
from aurafarm_sdk.models import Health
from fastapi import APIRouter, HTTPException, Query, Request

from aurafarm_hub.inventory import Inventory, Service, dependencies
from aurafarm_hub.registry import Registry, instance_key
from aurafarm_hub.store import HealthEvent

router = APIRouter()


def health_payload(health: Health | None, redact: Callable[[str], str]) -> dict[str, Any] | None:
    """Render a health model as JSON-ready data, redacting any secret in ``detail``."""
    if health is None:
        return None
    payload = health.model_dump(mode="json")
    if payload.get("detail") is not None:
        payload["detail"] = redact(payload["detail"])
    return payload


def _event_payload(event: HealthEvent, redact: Callable[[str], str]) -> dict[str, Any]:
    """Render one stored health event, redacting any secret in ``detail``."""
    payload = event.model_dump(mode="json")
    if payload.get("detail") is not None:
        payload["detail"] = redact(payload["detail"])
    return payload


async def _health_for(registry: Registry, entity: str | None) -> Health | None:
    """Return the health of the instance owning ``entity``, or ``None``."""
    if entity is None:
        return None
    adapter, instance, _ = parse_id(entity)
    return await registry.health(instance_key(adapter, instance))


def _service_payload(
    service: Service, health: Health | None, redact: Callable[[str], str]
) -> dict[str, Any]:
    """Build the list/detail representation of one service."""
    return {
        "id": service.id,
        "name": service.name,
        "host": service.host,
        "category": service.category,
        "url": service.url,
        "ports": list(service.ports),
        "entity": service.entity,
        "health": health_payload(health, redact),
    }


async def _dependency_payloads(
    inventory: Inventory, registry: Registry, service_id: str
) -> list[dict[str, Any]]:
    """Build dependency entries in ``dependencies()`` order, with their health status."""
    entries: list[dict[str, Any]] = []
    for dependency_id in dependencies(inventory, service_id):
        dependency = inventory.service(dependency_id)
        health = await _health_for(registry, dependency.entity)
        entries.append(
            {
                "id": dependency.id,
                "name": dependency.name,
                "health_status": health.status.value if health is not None else None,
            }
        )
    return entries


@router.get("/api/services")
async def list_services(request: Request) -> list[dict[str, Any]]:
    """Return every inventory service with its health, sorted by id."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    payloads = [
        _service_payload(service, await _health_for(registry, service.entity), registry.redact)
        for service in sorted(inventory.services, key=lambda item: item.id)
    ]
    return payloads


@router.get("/api/services/{service_id}")
async def get_service(service_id: str, request: Request) -> dict[str, Any]:
    """Return one service with its dependencies; unknown ids are a 404."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    try:
        service = inventory.service(service_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=registry.redact("unknown service")) from None
    payload = _service_payload(
        service, await _health_for(registry, service.entity), registry.redact
    )
    payload["dependencies"] = await _dependency_payloads(inventory, registry, service_id)
    return payload


@router.get("/api/services/{service_id}/history")
async def get_service_history(
    service_id: str,
    request: Request,
    limit: int = Query(50, ge=1, le=500),
) -> dict[str, Any]:
    """Return the recorded health history of the instance that owns the service."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    try:
        service = inventory.service(service_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=registry.redact("unknown service")) from None
    store = request.app.state.store
    if store is None:
        raise HTTPException(status_code=503, detail="store not open")
    instance: str | None = None
    events: list[dict[str, Any]] = []
    if service.entity is not None:
        adapter, name, _ = parse_id(service.entity)
        instance = instance_key(adapter, name)
        events = [
            _event_payload(event, registry.redact)
            for event in store.health_history(instance, limit)
        ]
    return {"service": service.id, "instance": instance, "events": events}
