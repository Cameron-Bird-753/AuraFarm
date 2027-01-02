"""A service shows its own machine, camera or device, not only the connection to its server."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from aurafarm_hub import registry
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_hub.logs.collector import HubEvent
from aurafarm_hub.logs.events import HubEvents
from aurafarm_hub.poller import Poller
from aurafarm_hub.store import Store
from aurafarm_mocklab.app import create_app as mocklab
from fastapi.testclient import TestClient

ADAPTERS = Path(__file__).resolve().parents[2] / "adapters"
SECRETS = {"PROXMOX__X__API_TOKEN": "a@b!c=made-up", "HOMEASSISTANT__X__TOKEN": "made-up"}
SECRETS |= {"FRIGATE__X__USERNAME": "made-up", "FRIGATE__X__PASSWORD": "made-up"}
ENTITIES = {
    "web": "proxmox:x:vm/100",
    "media": "proxmox:x:vm/105",
    "gone": "proxmox:x:vm/999",
    "front": "frigate:x:camera/front_door",
    "porch": "frigate:x:camera/porch",
    "nvr": "frigate:x:server",
    "light": "homeassistant:x:light.kitchen",
    "ha": "homeassistant:x:core",
}


class Lab:
    """The hub with the three real adapters, which talk to mocklab in memory."""

    def __init__(self, folder: Path) -> None:
        host = {"id": "pve", "name": "pve", "kind": "x", "entity": "proxmox:x:node/pve-sample"}
        files: dict[str, Any] = {
            "vlans.yaml": [],
            "hosts.yaml": [host],
            "services.yaml": [
                {"id": key, "name": key, "host": "pve", "category": "x", "entity": entity}
                for key, entity in ENTITIES.items()
            ],
            "status.yaml": [{"service": key, "name": key} for key in ENTITIES],
            "instances.yaml": [
                {"adapter": name, "instance": "x", "config": {"http": {"base_url": "https://x"}}}
                for name in ("proxmox", "frigate", "homeassistant")
            ],
        }
        for name, data in files.items():
            (folder / name).write_text(yaml.safe_dump(data), encoding="utf-8")
        self.app = create_app(Settings(inventory_dir=folder, auth="off"))
        self.registry = self.app.state.registry
        self.calls: list[str] = []
        self.mocks = {}
        for key, adapter in self.registry.instances.items():
            name = key.split(":")[0]
            self.mocks[name] = mocklab(ADAPTERS / name / "fixtures" / "http" / "sample")
            adapter._transport = self._transport(name)
        self.app.state.store = Store.open(":memory:")
        self.registry.attach_store(self.app.state.store)
        self.client = TestClient(self.app)

    def _transport(self, name: str) -> httpx.MockTransport:
        inner = httpx.ASGITransport(app=self.mocks[name])

        async def send(request: httpx.Request) -> httpx.Response:
            self.calls.append(f"{name} {request.url.path}")
            return await inner.handle_async_request(request)

        return httpx.MockTransport(send)

    async def poll(self) -> None:
        for key in self.registry.instances:
            await Poller(self.registry, 60)._poll(key, asyncio.Semaphore(1))

    def health(self) -> dict[str, Any]:
        return {item["id"]: item["health"] for item in self.client.get("/api/services").json()}


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Lab]:
    for name, value in SECRETS.items():
        monkeypatch.setenv(f"AURAFARM_SECRET_{name}", value)
    made = Lab(tmp_path)
    yield made
    made.app.state.store.close()


async def test_each_service_shows_its_own_state_without_more_calls(lab: Lab) -> None:
    await lab.poll()
    lab.calls.clear()
    health = lab.health()

    assert lab.calls == []
    assert {key: item and item["status"] for key, item in health.items()} == {
        "web": "up",
        "media": "down",
        "gone": None,
        "front": "up",
        "porch": "down",
        "nvr": "up",
        "light": "up",
        "ha": "up",
    }
    assert (health["media"]["reason"], health["porch"]["reason"]) == ("switched_off",) * 2


async def test_every_page_gives_the_same_answer(lab: Lab) -> None:
    await lab.poll()
    nodes = {item["id"]: item["status"] for item in lab.client.get("/api/topology").json()["nodes"]}
    public = {
        item["name"]: item["status"] for item in lab.client.get("/api/status").json()["services"]
    }
    assert nodes["host:pve"] == "up"
    for key, health in lab.health().items():
        status = health["status"] if health else "unknown"
        assert nodes[f"service:{key}"] == public[key] == status
        events = lab.client.get(f"/api/services/{key}/history").json()["events"]
        assert [item["status"] for item in events] == ([status] if health else [])


def test_what_is_not_known_yet_is_never_up(lab: Lab) -> None:
    # Only the connection was asked. Frigate's own check already reads its cameras.
    health = lab.health()
    assert [health[key] for key in ("web", "media", "light")] == [None] * 3
    assert health["ha"]["status"] == "up"


async def test_a_broken_connection_is_the_reason_for_everything_behind_it(lab: Lab) -> None:
    await lab.poll()
    for mock in lab.mocks.values():
        mock.state.fault = "auth"
    await lab.poll()
    assert {item and item["status"] for item in lab.health().values()} == {"down"}


async def test_behind_a_service_in_trouble_nothing_is_known(lab: Lab) -> None:
    await lab.poll()
    for mock in lab.mocks.values():
        mock.state.fault = "down"
    await lab.poll()
    health = lab.health()
    assert {key for key, item in health.items() if item is not None} == {"nvr", "ha"}
    assert health["ha"]["status"] == "degraded"


async def test_an_old_state_is_not_known(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    await lab.poll()

    class Later(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return datetime.now(UTC) + timedelta(hours=1)

    monkeypatch.setattr(registry, "datetime", Later)
    assert lab.health()["web"] is None


async def test_the_log_names_the_service_that_changed_and_not_its_neighbours(lab: Lab) -> None:
    events: list[HubEvent] = []
    inventory = lab.app.state.inventory
    lab.registry.attach_store(
        lab.app.state.store, HubEvents(inventory, events.append, own_state=lab.registry.own_state())
    )
    await lab.poll()
    text = {event.text for event in events}
    down = "media is down: switched_off (switched off in Proxmox), checked by proxmox:x:vm/105"
    assert down in text
    assert not any(line.startswith(("media is up", "gone is")) for line in text)
    (event,) = [event for event in events if event.service == "media"]
    assert (event.host, event.severity) == ("pve", "error")
