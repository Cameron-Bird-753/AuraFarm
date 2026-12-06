"""Tests for the YAML inventory models, loader and dependency lookup."""

from __future__ import annotations

from ipaddress import IPv6Address, ip_network
from pathlib import Path
from typing import Any

import pytest
import yaml
from aurafarm_hub.inventory import InventoryError, dependencies, load_inventory
from aurafarm_sdk.ids import parse_id

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_INVENTORY = REPO_ROOT / "inventory" / "demo"


def _vlan(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "users",
        "name": "Users",
        "vid": 10,
        "subnets": ["10.0.0.0/24"],
    }
    data.update(overrides)
    return data


def _host(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "pve1",
        "name": "pve1",
        "kind": "node",
        "addresses": [{"ip": "10.0.0.10", "vlan": "users"}],
        "entity": "demo:pve1:node/pve1",
    }
    data.update(overrides)
    return data


def _service(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "dns",
        "name": "DNS",
        "host": "pve1",
        "category": "network",
        "ports": [53],
        "entity": "demo:pve1:vm/101",
        "depends_on": [],
    }
    data.update(overrides)
    return data


def _write_inventory(
    directory: Path,
    *,
    vlans: list[dict[str, Any]] | None = None,
    hosts: list[dict[str, Any]] | None = None,
    services: list[dict[str, Any]] | None = None,
) -> None:
    """Write a valid inventory, with only the given kind overridden."""
    files = {
        "vlans.yaml": [_vlan()] if vlans is None else vlans,
        "hosts.yaml": [_host()] if hosts is None else hosts,
        "services.yaml": [_service()] if services is None else services,
    }
    for name, items in files.items():
        (directory / name).write_text(yaml.safe_dump(items), encoding="utf-8")


def _load_error(directory: Path) -> str:
    with pytest.raises(InventoryError) as excinfo:
        load_inventory(directory)
    return str(excinfo.value)


# --- demo inventory -------------------------------------------------------


def test_demo_inventory_loads() -> None:
    inv = load_inventory(DEMO_INVENTORY)

    assert [vlan.id for vlan in inv.vlans] == ["users", "services", "guests"]
    assert {host.id for host in inv.hosts} == {
        "pve1",
        "pve2",
        "opnsense",
        "truenas",
        "homeassistant",
    }
    assert len(inv.services) >= 6


def test_demo_inventory_has_ipv6_subnet_in_documentation_range() -> None:
    inv = load_inventory(DEMO_INVENTORY)
    documentation = ip_network("2001:db8::/32")

    assert any(
        subnet.version == 6 and subnet.subnet_of(documentation)
        for vlan in inv.vlans
        for subnet in vlan.subnets
    )


def test_demo_inventory_uses_private_and_documentation_addresses() -> None:
    inv = load_inventory(DEMO_INVENTORY)
    documentation = ip_network("2001:db8::/32")

    addresses = [address.ip for host in inv.hosts for address in host.addresses]
    assert addresses
    for address in addresses:
        if address.version == 4:
            assert address.is_private, address
        else:
            assert address in documentation, address


def test_demo_inventory_entities_are_global_ids() -> None:
    inv = load_inventory(DEMO_INVENTORY)
    entities = [host.entity for host in inv.hosts if host.entity]
    entities += [service.entity for service in inv.services if service.entity]

    assert entities
    for entity in entities:
        assert entity is not None
        assert parse_id(entity)


# --- dependency lookup ----------------------------------------------------


def test_dependencies_returns_demo_chain_in_order() -> None:
    inv = load_inventory(DEMO_INVENTORY)

    assert dependencies(inv, "media") == ["media-share", "storage", "dns"]
    assert dependencies(inv, "storage") == []


def test_dependencies_are_nearest_first_without_duplicates(tmp_path: Path) -> None:
    services = [
        _service(id="app", depends_on=["db", "dns"]),
        _service(id="db", depends_on=["dns"]),
        _service(id="dns"),
    ]
    _write_inventory(tmp_path, services=services)

    inv = load_inventory(tmp_path)

    # dns is both a direct dependency and db's dependency; it appears once,
    # after both direct dependencies.
    assert dependencies(inv, "app") == ["db", "dns"]


# --- loader errors --------------------------------------------------------


def test_duplicate_id_is_rejected(tmp_path: Path) -> None:
    _write_inventory(tmp_path, hosts=[_host(), _host(name="pve1 again")])

    message = _load_error(tmp_path)

    assert "hosts.yaml: host 'pve1': id:" in message


def test_unknown_host_is_rejected(tmp_path: Path) -> None:
    _write_inventory(tmp_path, services=[_service(host="ghost")])

    message = _load_error(tmp_path)

    assert "services.yaml: service 'dns': host:" in message
    assert "ghost" in message


def test_unknown_vlan_on_address_is_rejected(tmp_path: Path) -> None:
    host = _host(addresses=[{"ip": "10.0.0.10", "vlan": "ghost"}])
    _write_inventory(tmp_path, hosts=[host])

    message = _load_error(tmp_path)

    assert "hosts.yaml: host 'pve1': addresses[0].vlan:" in message
    assert "ghost" in message


def test_unknown_dependency_is_rejected(tmp_path: Path) -> None:
    _write_inventory(tmp_path, services=[_service(depends_on=["ghost"])])

    message = _load_error(tmp_path)

    assert "services.yaml: service 'dns': depends_on:" in message
    assert "ghost" in message


def test_dependency_cycle_is_rejected(tmp_path: Path) -> None:
    services = [
        _service(id="a", depends_on=["b"]),
        _service(id="b", depends_on=["c"]),
        _service(id="c", depends_on=["a"]),
    ]
    _write_inventory(tmp_path, services=services)

    message = _load_error(tmp_path)

    assert "services.yaml: dependency cycle: a -> b -> c -> a" in message


def test_vlan_id_zero_is_rejected(tmp_path: Path) -> None:
    _write_inventory(tmp_path, vlans=[_vlan(vid=0)])

    message = _load_error(tmp_path)

    assert "vlans.yaml: vlan 'users': vid:" in message


def test_port_out_of_range_is_rejected(tmp_path: Path) -> None:
    _write_inventory(tmp_path, services=[_service(ports=[0])])

    message = _load_error(tmp_path)

    assert "services.yaml: service 'dns': ports.0:" in message


def test_invalid_entity_is_rejected(tmp_path: Path) -> None:
    _write_inventory(tmp_path, hosts=[_host(entity="not-a-global-id")])

    message = _load_error(tmp_path)

    assert "hosts.yaml: host 'pve1': entity:" in message


def test_ipv6_address_is_accepted(tmp_path: Path) -> None:
    host = _host(addresses=[{"ip": "2001:db8::5", "vlan": "users"}])
    _write_inventory(tmp_path, hosts=[host])

    inv = load_inventory(tmp_path)

    address = inv.host("pve1").addresses[0]
    assert address.ip == IPv6Address("2001:db8::5")
    assert address.vlan == "users"


def test_lookup_helpers(tmp_path: Path) -> None:
    _write_inventory(tmp_path)

    inv = load_inventory(tmp_path)

    assert inv.host("pve1").name == "pve1"
    assert inv.service("dns").host == "pve1"
    with pytest.raises(KeyError):
        inv.host("ghost")
    with pytest.raises(KeyError):
        inv.service("ghost")
