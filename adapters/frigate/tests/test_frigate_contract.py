"""Contract run on the sample fixture folder."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.manifest import Capability
from aurafarm_sdk.testing import contract_problems


async def test_sample_conforms_to_the_contract(make_adapter, loaded, sample_dir) -> None:
    manifest, _ = loaded
    transport = ReplayTransport(sample_dir)

    problems = await contract_problems(make_adapter(transport), manifest)

    assert problems == []
    assert transport.unmatched == []


def test_manifest_lists_health_discover_and_state(loaded) -> None:
    manifest, _ = loaded

    for capability in (Capability.HEALTH, Capability.DISCOVER, Capability.STATE):
        assert capability in manifest.capabilities


HTTP_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "http"
FOLDERS = sorted(p.name for p in HTTP_DIR.iterdir() if p.is_dir())


def test_metrics_capability_is_listed(loaded) -> None:
    assert Capability.METRICS in loaded[0].capabilities


@pytest.mark.parametrize("folder", FOLDERS)
async def test_every_fixture_folder_conforms(make_adapter, loaded, folder) -> None:
    manifest, _ = loaded
    transport = ReplayTransport(HTTP_DIR / folder)

    problems = await contract_problems(make_adapter(transport, instance=folder), manifest)

    assert problems == []
    assert transport.unmatched == []
