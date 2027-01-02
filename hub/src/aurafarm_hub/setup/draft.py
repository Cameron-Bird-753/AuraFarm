"""Turn what the adapters found into new inventory items (first-run-spec.md section 4).

Only additions: an entity that the inventory names already gives nothing. What nobody
reported (dependencies, VLANs, addresses) is left out.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import Any

from aurafarm_sdk.ids import format_id, parse_id
from aurafarm_sdk.models import Entity

from aurafarm_hub.api.discovery import inventory_entities
from aurafarm_hub.inventory import Inventory
from aurafarm_hub.setup.probe import plain

#: Entity kinds a person can choose as services, with the category they get.
GUESTS = {"vm": "virtual machine", "lxc": "container"}


@dataclass
class Found:
    """One connected instance and what it reported."""

    adapter: str
    instance: str
    url: str
    entities: list[Entity]


@dataclass
class Additions:
    hosts: list[dict[str, Any]] = field(default_factory=list)
    services: list[dict[str, Any]] = field(default_factory=list)


def slug(name: str, taken: Collection[str], fallback: str) -> str:
    """A lower-case id from ``name`` that is not in ``taken``."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")[:56].rstrip("-") or fallback
    candidate, number = base, 2
    while candidate in taken:
        candidate, number = f"{base}-{number}", number + 1
    return candidate


def without_cluster_copies(found: Iterable[Found]) -> tuple[list[Found], list[str]]:
    """Drop what a second member of the same cluster repeats; also return those instances.

    Two instances with the same two or more nodes are one cluster. One node is no proof:
    ``pve`` is the name most installations start with.
    """
    kept: list[Found] = []
    copies: list[str] = []
    clusters: set[frozenset[str]] = set()
    for item in found:
        nodes = frozenset(entity.name for entity in item.entities if entity.kind == "node")
        if item.adapter == "proxmox" and len(nodes) > 1:
            if nodes in clusters:
                copies.append(item.instance)
                continue
            clusters.add(nodes)
        kept.append(item)
    return kept, copies


def guests(found: Iterable[Found], inventory: Inventory) -> list[Entity]:
    """VMs and containers that are not in the inventory; running ones first, then by name."""
    known = {entity for _, entity in inventory_entities(inventory)}
    items = [
        entity
        for item in found
        for entity in item.entities
        if entity.kind in GUESTS
        and entity.id not in known
        and entity.attributes.get("template") is not True
    ]
    return sorted(items, key=lambda item: (not is_running(item), item.name.lower(), item.id))


def is_camera(entity: Entity) -> bool:
    """A camera that Frigate uses; one that is switched off there would look healthy here."""
    return entity.kind == "camera" and entity.attributes.get("enabled") is not False


def is_running(entity: Entity) -> bool:
    return entity.attributes.get("status") == "running"


class _Draft:
    def __init__(self, inventory: Inventory) -> None:
        self.added = Additions()
        self.known = {entity for _, entity in inventory_entities(inventory)}
        self._host_ids = {host.id for host in inventory.hosts}
        self._service_ids = {service.id for service in inventory.services}
        #: entity id -> the host that stands for it, or that its service is on
        self._host_of = {item.entity: item.host for item in inventory.services if item.entity}
        self._host_of |= {item.entity: item.id for item in inventory.hosts if item.entity}

    def host(self, entity_id: str, name: str, kind: str, wanted_id: str) -> str:
        """The id of the host for ``entity_id``, added when there is none."""
        if entity_id not in self._host_of:
            host_id = slug(wanted_id, self._host_ids, "host")
            self._host_ids.add(host_id)
            self._host_of[entity_id] = host_id
            self.added.hosts.append(
                {"id": host_id, "name": name, "kind": kind, "entity": entity_id}
            )
        return self._host_of[entity_id]

    def service(
        self, entity_id: str, name: str, host: str, category: str, url: str | None = None
    ) -> None:
        native = parse_id(entity_id)[2]
        service_id = slug(name, self._service_ids, slug(native, (), "service"))
        self._service_ids.add(service_id)
        item = {"id": service_id, "name": name, "host": host, "category": category}
        if url is not None:
            item["url"] = url
        self.added.services.append({**item, "entity": entity_id})


def draft(
    found: Iterable[Found],
    inventory: Inventory,
    chosen: Collection[str],
    left_out: Collection[str] = (),
) -> Additions:
    """The items to add: ``chosen`` guest ids, and everything else that is not ``left_out``."""
    made = _Draft(inventory)
    skip = made.known | set(left_out)
    for item in found:
        for entity in item.entities:
            name = plain(entity.name) or entity.id
            if entity.kind == "node" and entity.id not in skip:
                made.host(entity.id, name, "hypervisor", name)
            elif entity.kind in GUESTS and entity.id in chosen and entity.id not in made.known:
                node = str(entity.attributes.get("node"))
                node_id = format_id(item.adapter, item.instance, f"node/{node}")
                host = made.host(node_id, plain(node), "hypervisor", node)
                made.service(entity.id, name, host, GUESTS[entity.kind])
            elif entity.kind == "homeassistant" and entity.id not in skip:
                host = made.host(entity.id, name, "automation", item.instance)
                made.service(entity.id, name, host, "automation", item.url)
            elif entity.kind == "nvr" and entity.id not in skip:
                host = made.host(entity.id, name, "nvr", item.instance)
                made.service(entity.id, name, host, "nvr", item.url)
        for entity in item.entities:
            if is_camera(entity) and entity.id not in skip:
                server = format_id(item.adapter, item.instance, "server")
                host = made.host(server, "Frigate", "nvr", item.instance)
                made.service(entity.id, plain(entity.name) or entity.id, host, "camera")
    return made.added


def offered(found: Iterable[Found]) -> set[str]:
    """Entity ids that setup adds unless told otherwise: the ones to remember as offered."""
    return {
        entity.id
        for item in found
        for entity in item.entities
        if entity.kind in ("node", "homeassistant", "nvr")
        or is_camera(entity)
        or (entity.kind in GUESTS and is_running(entity))
    }
