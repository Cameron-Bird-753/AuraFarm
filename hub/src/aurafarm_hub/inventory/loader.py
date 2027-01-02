"""Load and validate the YAML inventory.

Every file is read with :func:`yaml.safe_load`; any problem is reported as an
:class:`InventoryError` naming the file, the item (its id, or the index when the
id is missing) and the field.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel, ValidationError

from .models import Host, Inventory, PublicService, Service, Vlan

VLAN_FILE = "vlans.yaml"
HOST_FILE = "hosts.yaml"
SERVICE_FILE = "services.yaml"
#: Optional: without it nothing is public.
STATUS_FILE = "status.yaml"


class InventoryError(ValueError):
    """A YAML inventory file is missing, malformed or inconsistent."""


class _HasId(Protocol):
    id: str


def _format_validation_error(filename: str, label: str, exc: ValidationError) -> str:
    """Build ``<file>: <item>: <field>: <message>`` from a pydantic error."""
    error = exc.errors()[0]
    field = ".".join(str(part) for part in error.get("loc", ())) or "(root)"
    return f"{filename}: {label}: {field}: {error['msg']}"


def _read_list(directory: Path, filename: str) -> list[Any]:
    """Read ``directory/filename`` as a top-level YAML list."""
    path = directory / filename
    if not path.is_file():
        raise InventoryError(f"{filename}: file not found in {directory}")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InventoryError(f"{filename}: cannot read file: {exc}") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise InventoryError(f"{filename}: invalid YAML: {exc}") from None
    if data is None:
        return []
    if not isinstance(data, list):
        raise InventoryError(f"{filename}: expected a top-level list of items")
    return data


def _load_items[ModelT: BaseModel](
    directory: Path, filename: str, kind: str, model: type[ModelT]
) -> list[ModelT]:
    """Validate every list item in ``filename`` with ``model``."""
    items = _read_list(directory, filename)
    parsed: list[ModelT] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise InventoryError(f"{filename}: {kind} at index {index}: expected a mapping")
        item_id = item.get("id")
        label = f"{kind} {item_id!r}" if isinstance(item_id, str) else f"{kind} at index {index}"
        try:
            parsed.append(model.model_validate(item))
        except ValidationError as exc:
            raise InventoryError(_format_validation_error(filename, label, exc)) from None
    return parsed


def _check_unique(items: Sequence[_HasId], filename: str, kind: str) -> None:
    """Reject duplicate ids within one kind."""
    seen: set[str] = set()
    for item in items:
        if item.id in seen:
            raise InventoryError(f"{filename}: {kind} {item.id!r}: id: duplicate {kind} id")
        seen.add(item.id)


def _check_references(vlans: list[Vlan], hosts: list[Host], services: list[Service]) -> None:
    """Reject references to VLANs, hosts and services that do not exist."""
    vlan_ids = {vlan.id for vlan in vlans}
    host_ids = {host.id for host in hosts}
    service_ids = {service.id for service in services}

    for host in hosts:
        for index, address in enumerate(host.addresses):
            if address.vlan is not None and address.vlan not in vlan_ids:
                raise InventoryError(
                    f"{HOST_FILE}: host {host.id!r}: addresses[{index}].vlan: "
                    f"unknown VLAN {address.vlan!r}"
                )

    for service in services:
        if service.host not in host_ids:
            raise InventoryError(
                f"{SERVICE_FILE}: service {service.id!r}: host: unknown host {service.host!r}"
            )
        for dependency in service.depends_on:
            if dependency not in service_ids:
                raise InventoryError(
                    f"{SERVICE_FILE}: service {service.id!r}: depends_on: "
                    f"unknown service {dependency!r}"
                )


def _check_cycles(services: list[Service]) -> None:
    """Reject dependency cycles, naming the services that form the cycle."""
    depends_on = {service.id: service.depends_on for service in services}

    def visit(service_id: str, state: dict[str, int], stack: list[str]) -> list[str] | None:
        state[service_id] = 1
        stack.append(service_id)
        for dependency in depends_on[service_id]:
            mark = state.get(dependency, 0)
            if mark == 1:
                return [*stack[stack.index(dependency) :], dependency]
            if mark == 0:
                cycle = visit(dependency, state, stack)
                if cycle is not None:
                    return cycle
        stack.pop()
        state[service_id] = 2
        return None

    state: dict[str, int] = {}
    stack: list[str] = []
    for service in services:
        if state.get(service.id, 0) == 0:
            cycle = visit(service.id, state, stack)
            if cycle is not None:
                raise InventoryError(f"{SERVICE_FILE}: dependency cycle: {' -> '.join(cycle)}")


def _load_public(directory: Path, services: list[Service]) -> list[PublicService]:
    """Read the services of the public status page, each listed once and in the inventory."""
    if not (directory / STATUS_FILE).exists():
        return []
    public = _load_items(directory, STATUS_FILE, "entry", PublicService)
    known = {service.id for service in services}
    seen: set[str] = set()
    for item in public:
        if item.service not in known:
            raise InventoryError(f"{STATUS_FILE}: service: unknown service {item.service!r}")
        if item.service in seen:
            raise InventoryError(f"{STATUS_FILE}: service: {item.service!r} is listed twice")
        seen.add(item.service)
    return public


def load_inventory(directory: Path) -> Inventory:
    """Load ``vlans.yaml``, ``hosts.yaml``, ``services.yaml`` and ``status.yaml`` (optional)."""
    directory = Path(directory)
    vlans = _load_items(directory, VLAN_FILE, "vlan", Vlan)
    hosts = _load_items(directory, HOST_FILE, "host", Host)
    services = _load_items(directory, SERVICE_FILE, "service", Service)

    _check_unique(vlans, VLAN_FILE, "vlan")
    _check_unique(hosts, HOST_FILE, "host")
    _check_unique(services, SERVICE_FILE, "service")
    _check_references(vlans, hosts, services)
    _check_cycles(services)

    return Inventory(
        vlans=vlans, hosts=hosts, services=services, public=_load_public(directory, services)
    )
