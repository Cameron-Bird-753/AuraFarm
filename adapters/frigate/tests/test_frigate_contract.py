"""Contract run on the sample fixture folder."""

from __future__ import annotations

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
