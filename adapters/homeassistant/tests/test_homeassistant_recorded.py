"""Run health and discover on every fixture folder, including later owner recordings."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.ids import parse_id
from aurafarm_sdk.models import Health

HTTP_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "http"
FOLDERS = sorted(p.name for p in HTTP_DIR.iterdir() if p.is_dir())


def test_there_is_at_least_one_fixture_folder() -> None:
    assert "sample" in FOLDERS


@pytest.mark.parametrize("folder", FOLDERS)
async def test_health_and_discover_on_every_folder(make_adapter, folder) -> None:
    transport = ReplayTransport(HTTP_DIR / folder)
    adapter = make_adapter(transport, instance=folder)

    health = await adapter.health()
    entities = await adapter.discover()

    assert isinstance(health, Health)
    assert entities
    for entity in entities:
        adapter_id, instance, _ = parse_id(entity.id)
        assert (adapter_id, instance) == ("homeassistant", folder)
    assert transport.unmatched == []
