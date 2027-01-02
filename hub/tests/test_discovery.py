"""Tests for discovery proposals against the YAML inventory."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import aurafarm_hub.registry as registry_module
import httpx
import pytest
import yaml
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.loader import load_manifest
from aurafarm_sdk.models import Entity, ErrorCode
from fastapi import FastAPI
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


class _Scripted:
    """Adapter stub that counts its questions and can be told to fail."""

    adapter_id = "demo"
    calls = 0
    broken = False

    def __init__(self, instance: str, config: Any, secrets: object) -> None:
        self.instance = instance

    async def discover(self) -> list[Entity]:
        type(self).calls += 1
        await asyncio.sleep(0.01)
        if self.broken:
            raise RuntimeError
        return [Entity(id=f"demo:{self.instance}:vm/1", kind="vm", name="x")]


@pytest.fixture
def scripted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[type, FastAPI, list[float]]:
    """A hub with one instance, its adapter class, and a clock the test moves."""

    class Adapter(_Scripted):
        pass

    inventory_dir = _copy_demo_inventory(tmp_path)
    (inventory_dir / "instances.yaml").write_text(
        "- {adapter: demo, instance: pve1}", encoding="utf-8"
    )
    manifest = load_manifest(DEMO_MANIFEST)
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (manifest, Adapter))
    now = [100.0]
    monkeypatch.setattr(registry_module, "monotonic", lambda: now[0])
    return Adapter, create_app(_settings(tmp_path, inventory_dir)), now


async def test_open_tabs_share_one_answer_of_the_service(scripted) -> None:
    adapter, app, now = scripted
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        answers = await asyncio.gather(*(client.get("/api/discovery") for _ in range(5)))
        assert adapter.calls == 1
        assert {answer.json()["checked_at"] for answer in answers} == {
            answers[0].json()["checked_at"]
        }

        now[0] += registry_module.DISCOVERY_MAX_AGE - 1
        again = await client.get("/api/discovery")
        assert adapter.calls == 1
        # The answer says how old it is.
        assert again.json()["checked_at"] == answers[0].json()["checked_at"]

        now[0] += 1
        later = await client.get("/api/discovery")
        assert adapter.calls == 2
        assert later.json()["checked_at"] > again.json()["checked_at"]


def test_run_again_asks_again_but_not_for_every_press(scripted) -> None:
    adapter, app, now = scripted
    client = TestClient(app)
    client.get("/api/discovery")

    now[0] += 5
    for _ in range(3):
        assert client.get("/api/discovery?fresh=true").status_code == 200

    assert adapter.calls == 2


def test_a_failure_is_not_kept_as_long_as_an_answer(scripted) -> None:
    adapter, app, now = scripted
    client = TestClient(app)
    adapter.broken = True
    for _ in range(2):
        assert client.get("/api/discovery").json()["errors"] != []
    assert adapter.calls == 1

    adapter.broken = False
    now[0] += registry_module.DISCOVERY_ERROR_MAX_AGE

    assert client.get("/api/discovery").json()["errors"] == []


def test_a_shared_answer_is_saved_once(scripted, monkeypatch: pytest.MonkeyPatch) -> None:
    _, app, _ = scripted
    with TestClient(app) as client:
        saved: list[str] = []
        save = app.state.store.save_entities
        monkeypatch.setattr(
            app.state.store,
            "save_entities",
            lambda key, *rest: (saved.append(key), save(key, *rest)),
        )
        client.get("/api/discovery")
        client.get("/api/discovery")

    assert saved == ["demo:pve1"]
