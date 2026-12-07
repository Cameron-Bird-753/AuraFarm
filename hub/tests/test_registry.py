"""Tests for the adapter registry: instances, health cache, timeout and errors."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aurafarm_hub.registry as registry_module
import pytest
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.registry import Registry, instance_key, load_instances
from aurafarm_hub.secrets import ScopedSecrets, SecretAccessError
from aurafarm_hub.store import Store
from aurafarm_sdk.loader import load_manifest
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_MANIFEST = REPO_ROOT / "adapters" / "demo" / "manifest.yaml"
DEMO_INSTANCES = ["pve1", "pve2", "opnsense", "truenas", "homeassistant"]


def _settings() -> Settings:
    return load_settings(env={})


def _use_stub(monkeypatch: pytest.MonkeyPatch, adapter_class: type) -> None:
    """Make every adapter folder load ``adapter_class`` instead of the real one."""
    manifest = load_manifest(DEMO_MANIFEST)
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (manifest, adapter_class))


class _CountingAdapter:
    """Adapter stub that counts its health calls."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: object) -> None:
        self.instance = instance
        self.calls = 0

    async def health(self) -> Health:
        self.calls += 1
        return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))


class _SlowAdapter:
    """Adapter stub whose health call never returns in time."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: object) -> None:
        self.instance = instance

    async def health(self) -> Health:
        await asyncio.sleep(10)
        return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))


class _RaisingAdapter:
    """Adapter stub that raises with a message that must not leak."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: object) -> None:
        self.instance = instance

    async def health(self) -> Health:
        raise RuntimeError("secret: api_key is hunter2")


class _LeakingAdapter:
    """Adapter stub that puts a configured secret into its health detail."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: Any) -> None:
        self.instance = instance
        self._secrets = secrets

    async def health(self) -> Health:
        marker = self._secrets.get("api_key")
        return Health(
            status=HealthStatus.DOWN,
            reason=ErrorCode.DEGRADED,
            detail=f"pool tank: token {marker} rejected",
            checked_at=datetime.now(UTC),
        )


# --- instances ------------------------------------------------------------


def test_demo_instances_file_lists_five_demo_instances() -> None:
    instances = load_instances(REPO_ROOT / "inventory" / "demo" / "instances.yaml")

    assert [item.instance for item in instances] == DEMO_INSTANCES
    assert all(item.adapter == "demo" for item in instances)
    assert all(item.config == {"fixture": item.instance} for item in instances)


def test_demo_instances_load_one_adapter_object_each() -> None:
    registry = Registry(_settings())

    adapters = registry.instances
    assert sorted(adapters) == sorted(instance_key("demo", name) for name in DEMO_INSTANCES)
    assert len({id(adapter) for adapter in adapters.values()}) == len(DEMO_INSTANCES)
    for name in DEMO_INSTANCES:
        adapter = adapters[instance_key("demo", name)]
        assert adapter.adapter_id == "demo"
        assert adapter.instance == name


def test_each_adapter_folder_is_loaded_once(monkeypatch: pytest.MonkeyPatch) -> None:
    paths: list[str] = []
    real_load_adapter = registry_module.load_adapter

    def counting_load_adapter(path: Path) -> tuple[object, type]:
        paths.append(Path(path).name)
        return real_load_adapter(path)

    monkeypatch.setattr(registry_module, "load_adapter", counting_load_adapter)

    Registry(_settings())

    assert paths == ["demo"]


async def test_unknown_instance_key_raises_key_error() -> None:
    registry = Registry(_settings())

    with pytest.raises(KeyError):
        await registry.health("demo:ghost")


# --- secrets --------------------------------------------------------------


def test_registry_scopes_each_adapter_to_its_manifest_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AURAFARM_SECRET_API_KEY", "marker-value")
    registry = Registry(_settings())
    adapter = registry.instances[instance_key("demo", "pve1")]

    assert isinstance(adapter._secrets, ScopedSecrets)
    assert adapter._secrets.get("api_key") == "marker-value"
    with pytest.raises(SecretAccessError):
        adapter._secrets.get("db_password")
    assert registry.redact("marker-value leaked") == "[redacted] leaked"


def test_registry_reads_file_secrets_from_settings_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AURAFARM_SECRET_API_KEY", raising=False)
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "api_key").write_text("from-file\n", encoding="utf-8")
    registry = Registry(Settings(data_dir=tmp_path, secrets_dir=secrets_dir))
    adapter = registry.instances[instance_key("demo", "pve1")]

    assert adapter._secrets.get("api_key") == "from-file"


# --- health cache ---------------------------------------------------------


async def test_health_reuses_cached_result(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _CountingAdapter)
    registry = Registry(_settings())
    key = instance_key("demo", "pve1")
    adapter = registry.instances[key]

    first = await registry.health(key)
    second = await registry.health(key)

    assert first is second
    assert first.status is HealthStatus.UP
    assert adapter.calls == 1


async def test_health_refetches_after_max_age(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _CountingAdapter)
    registry = Registry(_settings(), max_age=0)
    key = instance_key("demo", "pve1")
    adapter = registry.instances[key]

    await registry.health(key)
    await registry.health(key)

    assert adapter.calls == 2


async def test_refresh_bypasses_the_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _CountingAdapter)
    registry = Registry(_settings())
    key = instance_key("demo", "pve1")
    adapter = registry.instances[key]

    await registry.health(key)
    await registry.health(key, refresh=True)

    assert adapter.calls == 2


# --- failures -------------------------------------------------------------


async def test_slow_adapter_returns_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _SlowAdapter)
    registry = Registry(_settings(), timeout=0.05)

    health = await registry.health(instance_key("demo", "pve1"))

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.TIMEOUT
    assert health.detail is None
    assert health.checked_at.tzinfo is not None


async def test_raising_adapter_returns_unreachable_without_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_stub(monkeypatch, _RaisingAdapter)
    registry = Registry(_settings())

    health = await registry.health(instance_key("demo", "pve1"))

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.UNREACHABLE
    assert health.detail == "RuntimeError"
    assert "hunter2" not in health.model_dump_json()


# --- health recording -----------------------------------------------------


async def test_fresh_check_is_recorded_in_the_attached_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_stub(monkeypatch, _CountingAdapter)
    registry = Registry(_settings())
    store = Store.open(":memory:")
    try:
        registry.attach_store(store)

        health = await registry.health(instance_key("demo", "pve1"))

        assert store.latest_health("demo:pve1") == health
        events = store.health_history("demo:pve1", 10)
        assert len(events) == 1
        assert events[0].status is HealthStatus.UP
    finally:
        store.close()


async def test_cache_hit_records_no_event(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _CountingAdapter)
    registry = Registry(_settings())
    store = Store.open(":memory:")
    key = instance_key("demo", "pve1")
    try:
        registry.attach_store(store)
        adapter = registry.instances[key]

        await registry.health(key)
        await registry.health(key)

        assert adapter.calls == 1
        assert len(store.health_history(key, 10)) == 1
    finally:
        store.close()


async def test_recorded_detail_is_redacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = "s3cr3t-marker-value"
    monkeypatch.setenv("AURAFARM_SECRET_API_KEY", marker)
    _use_stub(monkeypatch, _LeakingAdapter)
    registry = Registry(_settings())
    key = instance_key("demo", "pve1")
    store = Store.open(":memory:")
    try:
        adapter = registry.instances[key]
        assert adapter._secrets.get("api_key") == marker
        registry.attach_store(store)

        await registry.health(key)

        event = store.health_history(key, 10)[0]
        assert event.detail is not None
        assert marker not in event.detail
        assert "[redacted]" in event.detail
        latest = store.latest_health(key)
        assert latest is not None
        assert latest.detail is not None
        assert marker not in latest.detail
    finally:
        store.close()


async def test_detached_store_records_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _CountingAdapter)
    registry = Registry(_settings(), max_age=0)
    store = Store.open(":memory:")
    key = instance_key("demo", "pve1")
    try:
        registry.attach_store(store)
        await registry.health(key)
        registry.detach_store()

        await registry.health(key)

        assert len(store.health_history(key, 10)) == 1
    finally:
        store.close()
