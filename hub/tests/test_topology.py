"""Tests for the topology endpoint on the demo inventory."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from aurafarm_hub.inventory import Inventory, load_inventory
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_INVENTORY = REPO_ROOT / "inventory" / "demo"


def _topology() -> dict[str, Any]:
    client = TestClient(create_app(load_settings(env={"AURAFARM_AUTH": "off"})))
    response = client.get("/api/topology")
    assert response.status_code == 200
    return response.json()


def _expected_node_ids(inventory: Inventory) -> set[str]:
    return (
        {f"vlan:{vlan.id}" for vlan in inventory.vlans}
        | {f"host:{host.id}" for host in inventory.hosts}
        | {f"service:{service.id}" for service in inventory.services}
    )


def test_every_inventory_item_is_a_node() -> None:
    inventory = load_inventory(DEMO_INVENTORY)

    nodes = _topology()["nodes"]

    assert {node["id"] for node in nodes} == _expected_node_ids(inventory)
    for node in nodes:
        assert set(node) == {"id", "kind", "label", "status"}
        assert node["kind"] == node["id"].split(":", 1)[0]


def test_every_depends_on_link_is_an_edge() -> None:
    inventory = load_inventory(DEMO_INVENTORY)

    edges = {(edge["source"], edge["target"], edge["kind"]) for edge in _topology()["edges"]}

    for service in inventory.services:
        for dependency in service.depends_on:
            assert (
                f"service:{service.id}",
                f"service:{dependency}",
                "depends_on",
            ) in edges


def test_inventory_links_are_edges_with_all_kinds() -> None:
    inventory = load_inventory(DEMO_INVENTORY)

    edges = {(edge["source"], edge["target"], edge["kind"]) for edge in _topology()["edges"]}

    for host in inventory.hosts:
        for address in host.addresses:
            if address.vlan is not None:
                assert (f"host:{host.id}", f"vlan:{address.vlan}", "in_vlan") in edges
    for service in inventory.services:
        assert (f"service:{service.id}", f"host:{service.host}", "runs_on") in edges
    assert {kind for _, _, kind in edges} == {"in_vlan", "runs_on", "depends_on"}


def test_no_edge_points_to_a_missing_node() -> None:
    topology = _topology()

    node_ids = {node["id"] for node in topology["nodes"]}
    for edge in topology["edges"]:
        assert edge["source"] in node_ids
        assert edge["target"] in node_ids


def test_node_status_comes_from_instance_health() -> None:
    nodes = {node["id"]: node for node in _topology()["nodes"]}

    assert nodes["service:media-share"]["status"] == "degraded"
    assert nodes["service:dns"]["status"] == "up"
    assert nodes["vlan:users"]["status"] == "unknown"
