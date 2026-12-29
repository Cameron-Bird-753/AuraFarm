"""inventory/mocklab loads and only points at 127.0.0.1."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from aurafarm_hub.inventory.loader import load_inventory
from aurafarm_hub.registry import load_instances

INVENTORY = Path(__file__).resolve().parents[2] / "inventory" / "mocklab"


def test_inventory_loads() -> None:
    inventory = load_inventory(INVENTORY)
    assert {host.id for host in inventory.hosts} == {"pve-sample", "ha-sample", "nvr-sample"}
    assert len(inventory.services) >= 5
    for item in [*inventory.hosts, *inventory.services]:
        assert item.entity is not None and ":sample:" in item.entity


def test_instances_point_at_loopback_with_a_short_timeout() -> None:
    instances = load_instances(INVENTORY / "instances.yaml")
    assert {(item.adapter, item.instance) for item in instances} == {
        ("proxmox", "sample"),
        ("homeassistant", "sample"),
        ("frigate", "sample"),
    }
    ports = {}
    for item in instances:
        http = item.config["http"]
        assert http["base_url"].split("://", 1)[1].startswith("127.0.0.1:")
        assert http["timeout"] == 2
        ports[item.adapter] = http["base_url"]
    assert ports["proxmox"] == "http://127.0.0.1:8801"
    assert ports["homeassistant"] == "http://127.0.0.1:8802"
    assert ports["frigate"] == "https://127.0.0.1:8803"


def test_check_targets_are_loopback() -> None:
    inventory = load_inventory(INVENTORY)
    for host in inventory.hosts:
        assert all(address.ip.is_loopback for address in host.addresses)
    for service in inventory.services:
        if service.url is not None:
            assert urlsplit(service.url).hostname == "localhost"


def test_service_urls_point_at_a_mock_with_a_fixture() -> None:
    fixtures = Path(__file__).resolve().parents[2] / "adapters"
    served = {
        8801: ("proxmox", "get__api2_json_version.json"),
        8802: ("homeassistant", "get__api_.json"),
        8803: ("frigate", "get__api_stats.json"),
    }
    urls = [s.url for s in load_inventory(INVENTORY).services if s.url is not None]
    assert len(urls) == len(served)
    for url in urls:
        parts = urlsplit(str(url))
        adapter, name = served[parts.port]
        assert name == "get_" + parts.path.replace("/", "_") + ".json"
        assert (fixtures / adapter / "fixtures" / "http" / "sample" / name).is_file()
