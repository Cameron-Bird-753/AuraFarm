"""Tests for discovery proposals against the YAML inventory."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import aurafarm_hub.registry as registry_module
import pytest
import yaml
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.loader import load_manifest
from aurafarm_sdk.models import ErrorCode
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_INVENTORY = REPO_ROOT / "inventory" / "demo"
DEMO_MANIFEST = REPO_ROOT / "adapters" / "demo" / "manifest.yaml"

DEMO_NEW_IDS = [
    "demo:homeassistant:sensor/outdoor_temperature",
    "demo:homeassistant:switch/garage",
    "demo:opnsense:interface/lan",
    "demo:opnsense:vlan/10",
    "demo:opnsense:vlan/20",
    "demo:opnsense:vlan/30",
    "demo:pve1:storage/local-lvm",
    "demo:pve1:vm/105",
    "demo:pve2:storage/local-lvm",
    "demo:truenas:disk/sda",
]


class _FailingTruenasDiscovery:
    """Adapter stub: every instance answers with nothing, truenas raises."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Any, secrets: object) -> None:
        self.instance = instance

    async def discover(self) -> list[object]:
        if self.instance == "truenas":
            raise RuntimeError("secret marker hunter2")
        return []


def _settings(tmp_path: Path, inventory_dir: Path = DEMO_INVENTORY) -> Settings:
    return Settings(
        inventory_dir=inventory_dir,
        data_dir=tmp_path / "data",
        poll_seconds=0,
        auth="off",
    )


def _copy_demo_inventory(tmp_path: Path) -> Path:
    """Copy the demo YAML files into ``tmp_path/inventory`` and return the folder."""
    inventory_dir = tmp_path / "inventory"
    inventory_dir.mkdir()
    for name in ("vlans.yaml", "hosts.yaml", "services.yaml", "instances.yaml"):
        shutil.copy(DEMO_INVENTORY / name, inventory_dir / name)
    return inventory_dir


def _append(inventory_dir: Path, name: str, item: dict[str, Any]) -> None:
    """Append one item to an inventory YAML file in ``inventory_dir``."""
    path = inventory_dir / name
    items: list[dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))
    items.append(item)
    path.write_text(yaml.safe_dump(items), encoding="utf-8")


def _entity_ids(body: dict[str, Any]) -> list[str]:
    return [item["id"] for item in body["new"]]


def test_demo_discovery_lists_only_the_unreferenced_entities(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/discovery")

        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"new", "missing", "matched", "errors", "checked_at"}
        assert _entity_ids(body) == DEMO_NEW_IDS
        assert all(set(item) == {"id", "kind", "name", "instance"} for item in body["new"])
        assert body["new"][0]["instance"] == "demo:homeassistant"
        assert body["new"][0]["kind"] == "sensor"
        assert body["missing"] == []
        assert body["matched"] == 10
        assert body["errors"] == []
        assert datetime.fromisoformat(body["checked_at"]).tzinfo is not None

    # The endpoint saved every reported entity while the store was open.
    with closing(sqlite3.connect(settings.db_path)) as connection:
        stored = connection.execute(
            "SELECT instance, kind, name, attributes, first_seen, last_seen "
            "FROM entities WHERE id = ?",
            ("demo:pve1:vm/101",),
        ).fetchone()
        count = connection.execute("SELECT COUNT(*) FROM entities").fetchone()
    assert count == (20,)
    assert stored is not None
    assert stored[:3] == ("demo:pve1", "vm", "dns-1")
    assert stored[3] == '{"cores": 2, "memory_mb": 2048, "state": "running"}'
    assert json.loads(stored[3]) == {"cores": 2, "memory_mb": 2048, "state": "running"}


def test_entities_the_adapter_does_not_report_are_missing(tmp_path: Path) -> None:
    inventory_dir = _copy_demo_inventory(tmp_path)
    _append(
        inventory_dir,
        "hosts.yaml",
        {"id": "ghost", "name": "Ghost", "kind": "vm", "entity": "demo:pve1:vm/999"},
    )
    _append(
        inventory_dir,
        "services.yaml",
        {
            "id": "ghost-share",
            "name": "Ghost share",
            "host": "truenas",
            "category": "storage",
            "entity": "demo:truenas:disk/sdb",
        },
    )
    client = TestClient(create_app(_settings(tmp_path, inventory_dir)))

    response = client.get("/api/discovery")

    assert response.status_code == 200
    body = response.json()
    assert body["missing"] == [
        {"item": "host:ghost", "entity": "demo:pve1:vm/999"},
        {"item": "service:ghost-share", "entity": "demo:truenas:disk/sdb"},
    ]
    assert body["matched"] == 10
    assert body["errors"] == []


def test_inventory_entity_of_an_unconfigured_instance_is_ignored(tmp_path: Path) -> None:
    inventory_dir = _copy_demo_inventory(tmp_path)
    _append(
        inventory_dir,
        "hosts.yaml",
        {"id": "ghost", "name": "Ghost", "kind": "vm", "entity": "demo:ghost:vm/1"},
    )
    client = TestClient(create_app(_settings(tmp_path, inventory_dir)))

    body = client.get("/api/discovery").json()

    assert body["missing"] == []
    assert body["errors"] == []


def test_failed_instance_is_in_errors_and_not_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = load_manifest(DEMO_MANIFEST)
    monkeypatch.setattr(
        registry_module,
        "load_adapter",
        lambda path: (manifest, _FailingTruenasDiscovery),
    )
    client = TestClient(create_app(_settings(tmp_path)))

    response = client.get("/api/discovery")

    assert response.status_code == 200
    body = response.json()
    assert body["errors"] == [{"instance": "demo:truenas", "reason": "unreachable: RuntimeError"}]
    assert "hunter2" not in response.text
    missing_items = {item["item"] for item in body["missing"]}
    assert "host:truenas" not in missing_items
    assert "service:storage" not in missing_items
    assert "service:media-share" not in missing_items
    assert body["new"] == []
    assert body["matched"] == 0


def test_discovery_never_writes_the_inventory_files(tmp_path: Path) -> None:
    inventory_dir = _copy_demo_inventory(tmp_path)
    paths = sorted(inventory_dir.glob("*.yaml"))
    before = {path.name: path.read_bytes() for path in paths}

    with TestClient(create_app(_settings(tmp_path, inventory_dir))) as client:
        assert client.get("/api/discovery").status_code == 200

    after = {path.name: path.read_bytes() for path in paths}
    assert after == before


def test_discovery_works_without_an_open_store(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    client = TestClient(app)

    response = client.get("/api/discovery")

    assert response.status_code == 200
    assert app.state.store is None
    assert not settings.db_path.exists()


def test_error_detail_is_redacted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = "s3cr3t-marker-value"
    monkeypatch.setenv("AURAFARM_SECRET_API_KEY", marker)

    class Leaking:
        adapter_id = "demo"

        def __init__(self, instance: str, config: Any, secrets: Any) -> None:
            self.instance = instance
            self._secrets = secrets

        async def discover(self) -> list[object]:
            raise AdapterHttpError(ErrorCode.DEGRADED, f"bad {self._secrets.get('api_key')}")

    manifest = load_manifest(DEMO_MANIFEST)
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (manifest, Leaking))

    response = TestClient(create_app(_settings(tmp_path))).get("/api/discovery")

    assert marker not in response.text
    assert response.json()["errors"][0]["reason"] == "degraded: bad [redacted]"
