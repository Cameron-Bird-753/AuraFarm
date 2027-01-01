"""Topology endpoint: the inventory as a prefixed node/edge graph.

See ``docs/architecture/hub-foundation-spec.md`` section 5. Node ids are
prefixed ``vlan:``, ``host:`` and ``service:``; a node's ``status`` is the
health status of the adapter instance it maps to, or ``"unknown"`` when it has
no entity. Edges point from the dependent item to the item it needs.
"""

from __future__ import annotations

import asyncio

from aurafarm_sdk.ids import parse_id
from fastapi import APIRouter, Request

from aurafarm_hub.inventory import Inventory
from aurafarm_hub.registry import Registry, instance_key

router = APIRouter()

Edge = tuple[str, str, str]


async def _node_status(registry: Registry, entity: str | None) -> str:
    """Return the health status behind ``entity``, or ``"unknown"``."""
    if entity is None:
        return "unknown"
    adapter, instance, _ = parse_id(entity)
    try:
        health = await registry.health(instance_key(adapter, instance))
    except KeyError:
        return "unknown"
    return health.status.value


def _add_edge(
    edges: list[dict[str, str]], seen: set[Edge], source: str, target: str, kind: str
) -> None:
    """Append ``source -> target`` once per (source, target, kind)."""
    key = (source, target, kind)
    if key in seen:
        return
    seen.add(key)
    edges.append({"source": source, "target": target, "kind": kind})


async def _nodes(inventory: Inventory, registry: Registry) -> list[dict[str, str]]:
    entities = [item.entity for item in (*inventory.hosts, *inventory.services)]
    # Asked at the same time; the answers come back in the order of ``entities``.
    statuses = iter(await asyncio.gather(*(_node_status(registry, item) for item in entities)))
    nodes: list[dict[str, str]] = []
    for vlan in inventory.vlans:
        nodes.append(
            {"id": f"vlan:{vlan.id}", "kind": "vlan", "label": vlan.name, "status": "unknown"}
        )
    for host in inventory.hosts:
        nodes.append(
            {
                "id": f"host:{host.id}",
                "kind": "host",
                "label": host.name,
                "status": next(statuses),
            }
        )
    for service in inventory.services:
        nodes.append(
            {
                "id": f"service:{service.id}",
                "kind": "service",
                "label": service.name,
                "status": next(statuses),
            }
        )
    return nodes


def _edges(inventory: Inventory) -> list[dict[str, str]]:
    edges: list[dict[str, str]] = []
    seen: set[Edge] = set()
    for host in inventory.hosts:
        for address in host.addresses:
            if address.vlan is not None:
                _add_edge(edges, seen, f"host:{host.id}", f"vlan:{address.vlan}", "in_vlan")
    for service in inventory.services:
        _add_edge(edges, seen, f"service:{service.id}", f"host:{service.host}", "runs_on")
        for dependency in service.depends_on:
            _add_edge(edges, seen, f"service:{service.id}", f"service:{dependency}", "depends_on")
    return edges


@router.get("/api/topology")
async def get_topology(request: Request) -> dict[str, list[dict[str, str]]]:
    """Return every inventory VLAN, host and service as nodes, plus their edges."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    return {"nodes": await _nodes(inventory, registry), "edges": _edges(inventory)}
