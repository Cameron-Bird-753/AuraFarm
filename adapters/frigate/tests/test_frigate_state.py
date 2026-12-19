"""State tests of the Frigate adapter (spec section 4)."""

from __future__ import annotations

import json

import pytest
from aurafarm_sdk.fixtures import ReplayTransport

F = "frigate:sample:"


async def test_state_of_the_server(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(F + "server")

    assert state.entity_id == F + "server"
    assert state.observed_at.utcoffset().total_seconds() == 0
    assert state.data == {
        "version": "0.14.1-f4f3cfa",
        "uptime_s": 86400,
        "latest_version": "0.14.1",
    }


async def test_state_of_a_camera_with_stats(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(F + "camera/front_door")

    assert state.data == {
        "enabled": True,
        "camera_fps": 5.0,
        "process_fps": 5.0,
        "detection_fps": 1.0,
        "skipped_fps": 0.0,
    }


async def test_state_of_a_camera_absent_from_stats_has_none_fps(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(F + "camera/porch")

    assert state.data == {
        "enabled": False,
        "camera_fps": None,
        "process_fps": None,
        "detection_fps": None,
        "skipped_fps": None,
    }


async def test_state_of_a_detector(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(F + "detector/coral")

    assert state.data == {"inference_speed_ms": 8.5}


async def test_state_of_the_recordings_mount(make_adapter, sample_dir) -> None:
    state = await make_adapter(ReplayTransport(sample_dir)).state(
        F + "storage/media/frigate/recordings"
    )

    assert state.data == {"total_mib": 1000000.0, "used_mib": 250000.5, "free_mib": 749999.5}


@pytest.mark.parametrize(
    "entity_id",
    [
        "frigate:other:server",
        "proxmox:sample:server",
        F + "camera/missing",
        F + "storage/nowhere",
        F + "",
        "not-an-id",
    ],
)
async def test_foreign_or_unknown_ids_raise_key_error(make_adapter, sample_dir, entity_id) -> None:
    with pytest.raises(KeyError):
        await make_adapter(ReplayTransport(sample_dir)).state(entity_id)


async def test_no_state_value_contains_a_url(make_adapter, sample_dir) -> None:
    adapter = make_adapter(ReplayTransport(sample_dir))

    for entity in await adapter.discover():
        state = await adapter.state(entity.id)
        assert "://" not in json.dumps(state.model_dump(mode="json"))
