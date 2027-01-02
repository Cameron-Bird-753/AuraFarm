"""Discovery proposals: compare what adapters find with the YAML inventory.

See ``docs/architecture/hub-store-spec.md`` section 3. The endpoint takes what every
discover-capable instance answered last, asking again when that is too old, saves it
once when the store is open, and returns the differences with the inventory. It
never writes the YAML files.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from aurafarm_sdk.ids import parse_id
from aurafarm_sdk.manifest import Capability
from aurafarm_sdk.models import Entity, ErrorCode
from fastapi import APIRouter, Query, Request

from aurafarm_hub.inventory import Inventory
from aurafarm_hub.registry import (
    DISCOVERY_MAX_AGE,
    Discovered,
    DiscoveryError,
    Registry,
    ask_each,
    instance_key,
)
from aurafarm_hub.store import Store

router = APIRouter()

#: ``fresh=true`` still reuses an answer this young: holding the button down asks nothing more.
FRESH_MAX_AGE = 5.0


def _inventory_entities(inventory: Inventory) -> list[tuple[str, str]]:
    """Return ``(item, entity)`` for every host and service that names one."""
    items: list[tuple[str, str]] = []
    for host in inventory.hosts:
        if host.entity is not None:
            items.append((f"host:{host.id}", host.entity))
    for service in inventory.services:
        if service.entity is not None:
            items.append((f"service:{service.id}", service.entity))
    return items


def _error_reason(error: DiscoveryError, redact: Callable[[str], str]) -> str:
    """Render a failure as ``timeout`` or ``<code>: <short detail>``, without secrets."""
    if error.detail is None:
        return error.reason.value
    return f"{error.reason.value}: {redact(error.detail)}"


def _new_proposals(
    entities: list[Entity], inventory_ids: set[str], instances: dict[str, str]
) -> list[dict[str, str]]:
    """Return reported entities that no inventory item names, sorted by id."""
    proposals = [
        {
            "id": entity.id,
            "kind": entity.kind,
            "name": entity.name,
            "instance": instances[entity.id],
        }
        for entity in entities
        if entity.id not in inventory_ids
    ]
    proposals.sort(key=lambda item: item["id"])
    return proposals


def _missing_items(
    inventory: Inventory,
    registry: Registry,
    answered: set[str],
    reported: set[str],
) -> list[dict[str, str]]:
    """Return inventory entities an answering instance did not report, sorted by item."""
    missing: list[dict[str, str]] = []
    for item, entity in _inventory_entities(inventory):
        adapter, name, _ = parse_id(entity)
        key = instance_key(adapter, name)
        if key not in registry.instances or key not in answered or entity in reported:
            continue
        missing.append({"item": item, "entity": entity})
    missing.sort(key=lambda entry: entry["item"])
    return missing


@router.get("/api/discovery")
async def discovery(request: Request, fresh: bool = Query(False)) -> dict[str, Any]:
    """Propose inventory changes; ``checked_at`` is the time of the oldest answer used."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    store: Store | None = request.app.state.store

    keys = sorted(key for key in registry.instances if registry.supports(key, Capability.DISCOVER))
    answered: set[str] = set()
    reported: set[str] = set()
    instances: dict[str, str] = {}
    entities: list[Entity] = []
    errors: list[dict[str, str]] = []
    max_age = FRESH_MAX_AGE if fresh else DISCOVERY_MAX_AGE
    answers = await ask_each(
        lambda key: registry.discovered(key, max_age=max_age),
        keys,
        lambda: Discovered(datetime.now(UTC), DiscoveryError(ErrorCode.TIMEOUT)),
    )
    for key, answer in answers.items():
        found = answer.result
        if isinstance(found, DiscoveryError):
            errors.append({"instance": key, "reason": _error_reason(found, registry.redact)})
            continue
        answered.add(key)
        if store is not None and not answer.saved:
            store.save_entities(key, found, answer.checked_at)
            answer.saved = True
        for entity in found:
            reported.add(entity.id)
            instances[entity.id] = key
            entities.append(entity)

    checked_at = min((item.checked_at for item in answers.values()), default=datetime.now(UTC))
    inventory_entities = _inventory_entities(inventory)
    inventory_ids = {entity for _, entity in inventory_entities}
    return {
        "new": _new_proposals(entities, inventory_ids, instances),
        "missing": _missing_items(inventory, registry, answered, reported),
        "matched": sum(1 for _, entity in inventory_entities if entity in reported),
        "errors": sorted(errors, key=lambda item: item["instance"]),
        "checked_at": checked_at.isoformat(),
    }
