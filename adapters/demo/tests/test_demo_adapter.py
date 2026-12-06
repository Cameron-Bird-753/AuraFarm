"""Tests for the demo adapter and its recorded fixtures."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from aurafarm_sdk.loader import load_adapter
from aurafarm_sdk.manifest import Manifest
from aurafarm_sdk.models import ErrorCode, HealthStatus
from aurafarm_sdk.testing import contract_problems

#: Built from this file so the tests run from any working directory.
ADAPTER_DIR = Path(__file__).resolve().parents[1]
FIXTURES = ("pve1", "pve2", "opnsense", "truenas", "homeassistant")


class NoSecretReader:
    """Secret reader that fails the test if the adapter ever reads a secret."""

    def get(self, name: str) -> str:
        raise AssertionError(f"demo adapter must not read secret {name!r}")


@pytest.fixture(scope="module")
def loaded() -> tuple[Manifest, type]:
    return load_adapter(ADAPTER_DIR)


def make_adapter(loaded: tuple[Manifest, type], instance: str) -> Any:
    """Build the demo adapter for ``instance`` from its same-named fixture."""
    _, adapter_class = loaded
    config: Mapping[str, Any] = {"fixture": instance}
    return adapter_class(instance, config, NoSecretReader())


def test_load_adapter_returns_manifest_and_class(loaded: tuple[Manifest, type]) -> None:
    manifest, adapter_class = loaded

    assert manifest.id == "demo"
    assert manifest.contract == 1
    assert manifest.entrypoint == "adapter:DemoAdapter"
    assert manifest.multi_instance is True
    assert adapter_class.__name__ == "DemoAdapter"


@pytest.mark.parametrize("fixture", FIXTURES)
async def test_every_fixture_conforms_to_the_contract(
    loaded: tuple[Manifest, type], fixture: str
) -> None:
    manifest, _ = loaded

    problems = await contract_problems(make_adapter(loaded, fixture), manifest)

    assert problems == []


@pytest.mark.parametrize("fixture", FIXTURES)
async def test_every_fixture_has_entities_states_metrics_and_checks(
    loaded: tuple[Manifest, type], fixture: str
) -> None:
    adapter = make_adapter(loaded, fixture)

    entities = await adapter.discover()
    metrics = await adapter.metrics()
    checks = await adapter.checks()

    assert len(entities) >= 3
    assert len(metrics) >= 2
    assert len(checks) >= 1
    for entity in entities:
        state = await adapter.state(entity.id)
        assert state.entity_id == entity.id


async def test_pve_nodes_expose_vm_105_under_different_global_ids(
    loaded: tuple[Manifest, type],
) -> None:
    pve1_ids = {entity.id for entity in await make_adapter(loaded, "pve1").discover()}
    pve2_ids = {entity.id for entity in await make_adapter(loaded, "pve2").discover()}

    assert "demo:pve1:vm/105" in pve1_ids
    assert "demo:pve2:vm/105" in pve2_ids
    assert "demo:pve1:vm/105" != "demo:pve2:vm/105"


async def test_truenas_health_is_degraded(loaded: tuple[Manifest, type]) -> None:
    health = await make_adapter(loaded, "truenas").health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "pool tank: scrub found 2 checksum errors"


async def test_homeassistant_health_is_down_and_unreachable(
    loaded: tuple[Manifest, type],
) -> None:
    health = await make_adapter(loaded, "homeassistant").health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.UNREACHABLE


async def test_state_of_unknown_entity_raises_key_error(
    loaded: tuple[Manifest, type],
) -> None:
    adapter = make_adapter(loaded, "pve1")

    with pytest.raises(KeyError):
        await adapter.state("demo:pve1:vm/999")
