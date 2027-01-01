"""The API asks the instances at the same time, and one failure stays one failure."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aurafarm_hub.registry as registry_module
import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_sdk.ids import format_id
from aurafarm_sdk.loader import load_manifest
from aurafarm_sdk.models import Entity, Health, HealthStatus
from fastapi.testclient import TestClient

MANIFEST = Path(__file__).resolve().parents[2] / "adapters" / "demo" / "manifest.yaml"
NAMES = ("a", "b", "c")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """A hub with three instances that answer only once all three were asked; ``b`` fails."""
    meeting = asyncio.Barrier(len(NAMES))

    class Meeting:
        adapter_id = "demo"

        def __init__(self, instance: str, config: Any, secrets: object) -> None:
            self.instance = instance

        async def _meet(self) -> None:
            await meeting.wait()
            if self.instance == "b":
                raise RuntimeError("secret: hunter2")

        async def health(self) -> Health:
            await self._meet()
            return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))

        async def discover(self) -> list[Entity]:
            await self._meet()
            return [Entity(id=format_id("demo", self.instance, "x"), kind="vm", name="x")]

    manifest = load_manifest(MANIFEST)
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (manifest, Meeting))
    services = [
        f"- {{id: s-{name}, name: {name}, host: h, category: x, entity: 'demo:{name}:x', "
        f"depends_on: [{', '.join(f's-{other}' for other in NAMES if name == 'a' < other)}]}}"
        for name in NAMES
    ]
    services.append("- {id: s-z, name: z, host: h, category: x, entity: 'demo:unknown:x'}")
    (tmp_path / "vlans.yaml").write_text("[]", encoding="utf-8")
    (tmp_path / "hosts.yaml").write_text("- {id: h, name: h, kind: physical}", encoding="utf-8")
    (tmp_path / "services.yaml").write_text("\n".join(services), encoding="utf-8")
    (tmp_path / "instances.yaml").write_text(
        "\n".join(f"- {{adapter: demo, instance: {name}}}" for name in NAMES), encoding="utf-8"
    )
    app = create_app(
        Settings(inventory_dir=tmp_path, data_dir=tmp_path, poll_seconds=0, auth="off")
    )
    app.state.registry._timeout = 1.0
    return TestClient(app, base_url="http://127.0.0.1")


def test_services(client: TestClient) -> None:
    rows = client.get("/api/services").json()

    assert [(row["id"], (row["health"] or {}).get("status")) for row in rows] == [
        ("s-a", "up"),
        ("s-b", "down"),
        ("s-c", "up"),
        ("s-z", None),
    ]
    assert rows[1]["health"]["detail"] == "RuntimeError"


def test_service_with_its_dependencies(client: TestClient) -> None:
    body = client.get("/api/services/s-a").json()

    assert body["health"]["status"] == "up"
    assert [(row["id"], row["health_status"]) for row in body["dependencies"]] == [
        ("s-b", "down"),
        ("s-c", "up"),
    ]


def test_topology(client: TestClient) -> None:
    nodes = client.get("/api/topology").json()["nodes"]

    assert [(node["id"], node["status"]) for node in nodes] == [
        ("host:h", "unknown"),
        ("service:s-a", "up"),
        ("service:s-b", "down"),
        ("service:s-c", "up"),
        ("service:s-z", "unknown"),
    ]


def test_discovery(client: TestClient) -> None:
    body = client.get("/api/discovery").json()

    assert body["matched"] == 2
    assert body["errors"] == [{"instance": "demo:b", "reason": "unreachable: RuntimeError"}]


def test_instance_that_is_not_configured_is_logged_at_start(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.clear()

    create_app(client.app.state.settings)

    assert [record.getMessage() for record in caplog.records] == [
        "service s-z has no health: demo:unknown is not in instances.yaml"
    ]


def test_demo_inventory_logs_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    create_app(Settings())

    assert caplog.records == []
