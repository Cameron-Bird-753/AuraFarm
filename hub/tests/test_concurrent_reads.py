"""The API asks the instances at the same time, and one failure stays one failure."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

import aurafarm_hub.registry as registry_module
import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_sdk.ids import format_id
from aurafarm_sdk.loader import load_manifest
from aurafarm_sdk.models import Entity, Health, HealthStatus, Metric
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


@pytest.mark.parametrize("path", ["services", "topology", "discovery", "instances", "resources"])
def test_at_most_four_instances_are_asked_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Six instances; the first has five services, which must not use up the slots."""
    running: list[str] = []
    asked: list[str] = []
    most: list[int] = []

    class Counting:
        adapter_id = "demo"

        def __init__(self, instance: str, config: Any, secrets: object) -> None:
            self.instance = instance

        async def health(self) -> Health:
            asked.append(self.instance)
            running.append(self.instance)
            most.append(len(running))
            await asyncio.sleep(0.02)
            running.remove(self.instance)
            return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))

        async def discover(self) -> list[Entity]:
            await self.health()
            return []

        async def metrics(self) -> list[Metric]:
            await self.health()
            return []

    manifest = load_manifest(MANIFEST)
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (manifest, Counting))
    owners = ["a"] * 5 + list("bcdef")
    (tmp_path / "vlans.yaml").write_text("[]", encoding="utf-8")
    (tmp_path / "hosts.yaml").write_text("- {id: h, name: h, kind: physical}", encoding="utf-8")
    (tmp_path / "services.yaml").write_text(
        "\n".join(
            f"- {{id: s{index}, name: n, host: h, category: x, entity: 'demo:{name}:x'}}"
            for index, name in enumerate(owners)
        ),
        encoding="utf-8",
    )
    (tmp_path / "instances.yaml").write_text(
        "\n".join(f"- {{adapter: demo, instance: {name}}}" for name in "abcdef"), encoding="utf-8"
    )
    app = create_app(
        Settings(inventory_dir=tmp_path, data_dir=tmp_path, poll_seconds=0, auth="off")
    )

    response = TestClient(app, base_url="http://127.0.0.1").get(f"/api/{path}")

    assert response.status_code == 200
    assert sorted(asked) == list("abcdef")
    assert most[:4] == [1, 2, 3, 4]
    assert max(most) == 4


def _hub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adapter: type, names: list[str]
) -> TestClient:
    manifest = load_manifest(MANIFEST)
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (manifest, adapter))
    for name in ("vlans", "hosts", "services"):
        (tmp_path / f"{name}.yaml").write_text("[]", encoding="utf-8")
    (tmp_path / "instances.yaml").write_text(
        "\n".join(f"- {{adapter: demo, instance: {name}}}" for name in names), encoding="utf-8"
    )
    app = create_app(
        Settings(inventory_dir=tmp_path, data_dir=tmp_path, poll_seconds=0, auth="off")
    )
    return TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False)


def _failures(body: Any, path: str) -> dict[str, str]:
    """The reason of each instance that failed, whichever route told it."""
    if path == "instances":
        rows = [(row["key"], row["health"]["reason"]) for row in body]
        return {key: reason for key, reason in rows if reason is not None}
    return {row["instance"]: row["reason"] for row in body["errors"]}


@pytest.mark.parametrize("path", ["instances", "resources", "discovery"])
def test_an_adapter_that_answers_nothing_fails_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    class Silent:
        def __init__(self, instance: str, config: Any, secrets: object) -> None:
            self.bad = instance == "b"

        async def health(self) -> Health | None:
            return None if self.bad else Health(status="up", checked_at=datetime.now(UTC))

        async def discover(self) -> list[Entity] | None:
            return None if self.bad else []

        async def metrics(self) -> list[Metric] | None:
            return None if self.bad else []

    response = _hub(tmp_path, monkeypatch, Silent, ["a", "b", "c"]).get(f"/api/{path}")

    assert response.status_code == 200
    failures = _failures(response.json(), path)
    assert list(failures) == ["demo:b"]
    assert failures["demo:b"].startswith("unreachable")


@pytest.mark.parametrize("path", ["instances", "resources", "discovery"])
def test_many_hanging_instances_do_not_hold_up_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """Three rounds of 5 s each, but the request is given 0.3 s."""
    stopped: list[str] = []

    class Hanging:
        def __init__(self, instance: str, config: Any, secrets: object) -> None:
            self.instance = instance

        async def health(self) -> Health:
            if self.instance != "a":
                try:
                    await asyncio.sleep(60)
                finally:
                    stopped.append(self.instance)
            return Health(status="up", checked_at=datetime.now(UTC))

        async def discover(self) -> list[Entity]:
            await self.health()
            return []

        async def metrics(self) -> list[Metric]:
            await self.health()
            return []

    monkeypatch.setattr(registry_module, "ASK_SECONDS", 0.3)
    names = list("abcdefghij")
    client = _hub(tmp_path, monkeypatch, Hanging, names)
    began = monotonic()

    response = client.get(f"/api/{path}")

    assert monotonic() - began < 3
    assert response.status_code == 200
    assert _failures(response.json(), path) == {f"demo:{name}": "timeout" for name in names[1:]}
    assert sorted(stopped) == ["b", "c", "d", "e"]


def test_a_request_is_answered_before_the_page_gives_up() -> None:
    assert registry_module.ASK_SECONDS < 30
