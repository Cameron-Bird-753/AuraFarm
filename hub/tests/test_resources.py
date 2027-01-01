"""Tests for ``GET /api/resources`` and the registry's metrics cache."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from aurafarm_hub.registry import CPU_HISTORY, METRICS_MAX_AGE, MetricsError, Registry
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.models import ErrorCode, Metric
from fastapi.testclient import TestClient

GIB = 1024**3
OFF = {"AURAFARM_POLL_SECONDS": "0", "AURAFARM_AUTH": "off"}


class _Adapter:
    """Stand-in with a scripted ``metrics()``."""

    def __init__(self, result: object) -> None:
        self.result = result
        self.calls = 0

    async def metrics(self) -> list[Metric]:
        self.calls += 1
        if isinstance(self.result, BaseException):
            raise self.result
        if self.result == "hang":
            await asyncio.sleep(10)
        return self.result  # type: ignore[return-value]


def test_demo_hosts_and_storage(tmp_path: Path) -> None:
    env = {**OFF, "AURAFARM_DATA": str(tmp_path / "data")}
    with TestClient(create_app(load_settings(env=env))) as client:
        body = client.get("/api/resources").json()

    assert body["wan"] is None
    assert body["errors"] == []
    hosts = {host["id"]: host for host in body["hosts"]}
    assert set(hosts) == {"pve1", "pve2"}
    assert hosts["pve1"]["cpu_pct"] == 18.0
    assert hosts["pve1"]["memory_used_bytes"] == int(9.4 * GIB)
    assert hosts["pve1"]["memory_total_bytes"] == 16 * GIB
    assert hosts["pve1"]["cpu_history"] == []
    storage = {(row["host"], row["name"]): row for row in body["storage"]}
    assert storage[("truenas", "tank")]["total_bytes"] == 4000 * GIB
    assert storage[("pve1", "local-lvm")]["used_bytes"] == int(132.5 * GIB)


def test_one_failing_or_slow_instance_does_not_fail_the_answer() -> None:
    app = create_app(load_settings(env=OFF))
    registry: Registry = app.state.registry
    registry._timeout = 0.05
    registry._adapters["demo:pve1"] = _Adapter(AdapterHttpError(ErrorCode.AUTH_FAILED, "secretive"))
    registry._adapters["demo:pve2"] = _Adapter("hang")
    registry._adapters["demo:truenas"] = _Adapter(RuntimeError("password=hunter2"))
    registry._adapters["demo:opnsense"] = _Adapter(
        [
            Metric(name="cpu_usage", value=0.1, unit="ratio", entity_id="demo:opnsense:node/ok"),
        ]
    )

    response = TestClient(app).get("/api/resources")

    assert response.status_code == 200
    assert response.json()["errors"] == [
        {"instance": "demo:pve1", "reason": "auth_failed"},
        {"instance": "demo:pve2", "reason": "timeout"},
        {"instance": "demo:truenas", "reason": "unreachable"},
    ]
    assert [host["id"] for host in response.json()["hosts"]] == ["ok"]
    assert "hunter2" not in response.text
    assert "secretive" not in response.text


def test_proxmox_node_and_storage_names() -> None:
    app = create_app(load_settings(env=OFF))
    registry: Registry = app.state.registry
    node = "proxmox:sample:node/n1"
    store = "proxmox:sample:storage/n1/local"
    metrics = [
        Metric(name="cpu_usage", value=0.5, unit="ratio", entity_id=node),
        Metric(name="disk_used", value=1, unit="bytes", entity_id=store),
        Metric(name="disk_total", value=2, unit="bytes", entity_id=store),
        Metric(name="cpu_usage", value=0.5, unit="ratio", entity_id="proxmox:sample:vm/1"),
    ]
    registry._adapters["demo:pve1"] = _Adapter(metrics)

    body = TestClient(app).get("/api/resources").json()

    assert [host["id"] for host in body["hosts"]] == ["n1", "pve2"]
    row = next(row for row in body["storage"] if row["id"] == store)
    assert (row["name"], row["host"]) == ("local", "n1")


async def test_metrics_are_cached_and_history_is_bounded() -> None:
    registry = create_app(load_settings(env={})).state.registry
    entity = "demo:pve1:node/pve1"
    adapter = _Adapter([Metric(name="cpu_usage", value=0.25, unit="ratio", entity_id=entity)])
    registry._adapters["demo:pve1"] = adapter

    await asyncio.gather(registry.metrics("demo:pve1"), registry.metrics("demo:pve1"))
    assert adapter.calls == 1
    assert registry.cpu_history(entity) == []

    for _ in range(CPU_HISTORY + 3):
        await registry.sample_metrics("demo:pve1")

    assert registry.cpu_history(entity) == [25.0] * CPU_HISTORY


def test_non_finite_and_unknown_unit_values_are_skipped() -> None:
    app = create_app(load_settings(env=OFF))
    registry: Registry = app.state.registry
    node = "demo:pve1:node/pve1"
    mount = "demo:pve1:storage/media"
    other = "demo:pve1:storage/odd"
    registry._adapters["demo:pve1"] = _Adapter(
        [
            Metric(name="cpu_usage", value=float("nan"), unit="ratio", entity_id=node),
            Metric(name="storage_used", value=1, unit="MiB", entity_id=mount),
            Metric(name="storage_total", value=2, unit="MiB", entity_id=mount),
            Metric(name="disk_used", value=float("inf"), unit="bytes", entity_id=other),
            Metric(name="disk_total", value=2, unit="bytes", entity_id=other),
            Metric(name="memory_used", value=1, unit="parsecs", entity_id=other),
        ]
    )

    response = TestClient(app).get("/api/resources")

    assert response.status_code == 200
    body = response.json()
    assert [host["id"] for host in body["hosts"]] == ["pve2"]
    rows = {row["id"]: row for row in body["storage"]}
    assert rows[mount]["total_bytes"] == 2 * 1024**2
    assert other not in rows


async def test_a_failure_is_cached_until_it_expires(monkeypatch) -> None:
    registry = create_app(load_settings(env={})).state.registry
    adapter = _Adapter(RuntimeError("down"))
    registry._adapters["demo:pve1"] = adapter
    now = [100.0]
    monkeypatch.setattr("aurafarm_hub.registry.monotonic", lambda: now[0])

    for _ in range(2):
        with pytest.raises(MetricsError):
            await registry.metrics("demo:pve1")
    assert adapter.calls == 1

    now[0] += METRICS_MAX_AGE
    with pytest.raises(MetricsError):
        await registry.metrics("demo:pve1")
    assert adapter.calls == 2


async def test_guests_get_no_cpu_history() -> None:
    registry = create_app(load_settings(env={})).state.registry
    guest = "demo:pve1:vm/101"
    registry._adapters["demo:pve1"] = _Adapter(
        [Metric(name="cpu_usage", value=0.2, unit="ratio", entity_id=guest)]
    )

    await registry.sample_metrics("demo:pve1")

    assert registry.cpu_history(guest) == []
