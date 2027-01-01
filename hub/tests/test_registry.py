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
from aurafarm_hub.registry import (
    DiscoveryError,
    MetricsError,
    Registry,
    instance_key,
    load_instances,
)
from aurafarm_hub.secrets import (
    ScopedSecrets,
    SecretAccessError,
    SecretMissingError,
    SecretUnreadableError,
)
from aurafarm_hub.store import Store
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.loader import load_manifest
from aurafarm_sdk.manifest import Capability, Manifest
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_MANIFEST = REPO_ROOT / "adapters" / "demo" / "manifest.yaml"
DEMO_INSTANCES = ["pve1", "pve2", "opnsense", "truenas", "homeassistant"]


def _settings() -> Settings:
    return load_settings(env={})


def _use_stub(
    monkeypatch: pytest.MonkeyPatch, adapter_class: type, manifest: Manifest | None = None
) -> None:
    """Make every adapter folder load ``adapter_class`` instead of the real one."""
    resolved = load_manifest(DEMO_MANIFEST) if manifest is None else manifest
    monkeypatch.setattr(registry_module, "load_adapter", lambda path: (resolved, adapter_class))


def _health_only_manifest() -> Manifest:
    """Return the demo manifest without the ``discover`` capability."""
    return load_manifest(DEMO_MANIFEST).model_copy(update={"capabilities": [Capability.HEALTH]})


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


class _SlowDiscoveryAdapter:
    """Adapter stub whose discovery never returns in time."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: object) -> None:
        self.instance = instance

    async def discover(self) -> list[object]:
        await asyncio.sleep(10)
        return []


class _RaisingDiscoveryAdapter:
    """Adapter stub whose discovery message must not leak."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: object) -> None:
        self.instance = instance

    async def discover(self) -> list[object]:
        raise RuntimeError("secret: api_key is hunter2")


class _NoDiscoverAdapter:
    """Adapter stub that counts discovery calls, for capability gating."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: object) -> None:
        self.instance = instance
        self.discover_calls = 0

    async def discover(self) -> list[object]:
        self.discover_calls += 1
        return []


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


# --- discovery ------------------------------------------------------------


async def test_discover_returns_the_demo_fixture_entities() -> None:
    registry = Registry(_settings())

    entities = await registry.discover(instance_key("demo", "pve1"))

    assert [entity.id for entity in entities] == [
        "demo:pve1:node/pve1",
        "demo:pve1:vm/101",
        "demo:pve1:vm/105",
        "demo:pve1:storage/local-lvm",
    ]
    assert entities[0].kind == "node"
    assert entities[0].name == "pve1"


async def test_slow_discover_raises_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_stub(monkeypatch, _SlowDiscoveryAdapter)
    registry = Registry(_settings(), timeout=0.05)

    with pytest.raises(DiscoveryError) as info:
        await registry.discover(instance_key("demo", "pve1"))

    assert info.value.reason is ErrorCode.TIMEOUT
    assert info.value.detail is None


async def test_failing_discover_keeps_only_the_exception_class_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_stub(monkeypatch, _RaisingDiscoveryAdapter)
    registry = Registry(_settings())

    with pytest.raises(DiscoveryError) as info:
        await registry.discover(instance_key("demo", "pve1"))

    assert info.value.reason is ErrorCode.UNREACHABLE
    assert info.value.detail == "RuntimeError"
    assert "hunter2" not in str(info.value)


async def test_instance_without_the_discover_capability_is_not_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_stub(monkeypatch, _NoDiscoverAdapter, manifest=_health_only_manifest())
    registry = Registry(_settings())
    key = instance_key("demo", "pve1")
    adapter = registry.instances[key]

    assert registry.supports(key, Capability.DISCOVER) is False
    assert await registry.discover(key) == []
    assert adapter.discover_calls == 0


@pytest.mark.parametrize(
    ("error", "reason", "detail"),
    [
        (AdapterHttpError(ErrorCode.AUTH_FAILED, "HTTP 401"), ErrorCode.AUTH_FAILED, "HTTP 401"),
        (AdapterHttpError(ErrorCode.DEGRADED, "HTTP 502"), ErrorCode.DEGRADED, "HTTP 502"),
        (SecretMissingError("hunter2"), ErrorCode.AUTH_FAILED, "SecretMissingError"),
        (SecretUnreadableError("hunter2"), ErrorCode.AUTH_FAILED, "SecretUnreadableError"),
        (PermissionError("hunter2"), ErrorCode.AUTH_FAILED, "PermissionError"),
        (KeyError("hunter2"), ErrorCode.UNREACHABLE, "KeyError"),
    ],
)
async def test_failing_discover_and_metrics_keep_the_error_code(
    monkeypatch: pytest.MonkeyPatch, error: Exception, reason: ErrorCode, detail: str
) -> None:
    async def fail(self: object) -> list[object]:
        raise error

    _use_stub(monkeypatch, _RaisingDiscoveryAdapter)
    monkeypatch.setattr(_RaisingDiscoveryAdapter, "discover", fail)
    monkeypatch.setattr(_RaisingDiscoveryAdapter, "metrics", fail, raising=False)
    registry = Registry(_settings())
    key = instance_key("demo", "pve1")

    with pytest.raises(DiscoveryError) as info:
        await registry.discover(key)
    with pytest.raises(MetricsError) as metrics_info:
        await registry.metrics(key)

    assert (info.value.reason, info.value.detail) == (reason, detail)
    assert metrics_info.value.reason is reason


# --- overlapping checks ---------------------------------------------------


@pytest.mark.parametrize("refresh", [False, True])
async def test_overlapping_health_calls_share_one_check(
    monkeypatch: pytest.MonkeyPatch, refresh: bool
) -> None:
    async def slow_health(self: _CountingAdapter) -> Health:
        self.calls += 1
        await asyncio.sleep(0.01)
        return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))

    _use_stub(monkeypatch, _CountingAdapter)
    monkeypatch.setattr(_CountingAdapter, "health", slow_health)
    registry = Registry(_settings(), max_age=0)
    key = instance_key("demo", "pve1")

    results = await asyncio.gather(*(registry.health(key, refresh=refresh) for _ in range(3)))

    assert registry.instances[key].calls == 1
    assert results[0] is results[1] is results[2]
    await registry.health(key, refresh=refresh)
    assert registry.instances[key].calls == 2


# --- closing --------------------------------------------------------------


async def test_aclose_closes_every_adapter_despite_bad_ones(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    closed: list[str] = []

    class Closing(_CountingAdapter):
        async def aclose(self) -> None:
            if self.instance == "pve1":
                raise RuntimeError("secret: hunter2")
            if self.instance == "pve2":
                await asyncio.sleep(60)
            closed.append(self.instance)

    _use_stub(monkeypatch, Closing)
    monkeypatch.setattr(registry_module, "CLOSE_SECONDS", 0.05)
    registry = Registry(_settings())
    registry._adapters["demo:plain"] = _CountingAdapter("plain", {}, None)

    await asyncio.wait_for(registry.aclose(), timeout=5)

    assert closed == ["opnsense", "truenas", "homeassistant"]
    assert "demo:pve1 failed to close: RuntimeError" in caplog.text
    assert "demo:pve2 did not close in time" in caplog.text
    assert "hunter2" not in caplog.text


async def test_aclose_without_closable_adapters_does_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_stub(monkeypatch, _CountingAdapter)

    await Registry(_settings()).aclose()


# --- timeouts the hub cuts short ------------------------------------------


def test_timeout_above_the_hub_limit_is_logged_at_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    (tmp_path / "instances.yaml").write_text(
        "- {adapter: demo, instance: high, config: {http: {timeout: 30}}}\n"
        "- {adapter: demo, instance: same, config: {http: {timeout: 5}}}\n"
        "- {adapter: demo, instance: unset, config: {http: {}}}\n"
        "- {adapter: demo, instance: none}\n",
        encoding="utf-8",
    )
    _use_stub(monkeypatch, _CountingAdapter)

    Registry(Settings(inventory_dir=tmp_path))

    assert [record.getMessage() for record in caplog.records] == [
        "demo:high: http.timeout of 30 s has no effect, the hub stops every call after 5 s"
    ]


async def test_aclose_survives_adapters_whose_aclose_is_not_a_coroutine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    closed: list[str] = []

    class Plain(_CountingAdapter):
        def aclose(self) -> None:
            if self.instance == "pve1":
                raise RuntimeError("hunter2")
            closed.append(self.instance)

    _use_stub(monkeypatch, Plain)
    registry = Registry(_settings())
    registry.instances["demo:pve2"].aclose = "not callable"

    await registry.aclose()

    assert closed == ["opnsense", "truenas", "homeassistant"]
    assert "demo:pve1 failed to close: RuntimeError" in caplog.text
    assert "demo:pve2 failed to close: TypeError" in caplog.text
