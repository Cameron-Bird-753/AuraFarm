"""Discover tests of the Frigate adapter (spec section 4)."""

from __future__ import annotations

from typing import Any

import httpx
from aurafarm_sdk.fixtures import ReplayTransport

F = "frigate:sample:"


def mock(config: Any, stats: Any = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/login":
            return httpx.Response(200, json={})
        if request.url.path == "/api/config":
            return httpx.Response(200, json=config)
        if request.url.path == "/api/stats":
            return httpx.Response(200, json=stats if stats is not None else {})
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


async def test_sample_ids_kinds_and_names(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    entities = await make_adapter(transport).discover()

    assert transport.unmatched == []
    assert [(e.id, e.kind, e.name) for e in entities] == [
        (F + "camera/back_yard", "camera", "back_yard"),
        (F + "camera/front_door", "camera", "front_door"),
        (F + "camera/porch", "camera", "porch"),
        (F + "detector/coral", "detector", "coral"),
        (F + "server", "nvr", "Frigate"),
        (F + "storage/media/frigate/clips", "storage", "/media/frigate/clips"),
        (F + "storage/media/frigate/recordings", "storage", "/media/frigate/recordings"),
        (F + "storage/tmp/cache", "storage", "/tmp/cache"),
    ]


async def test_sample_attributes(make_adapter, sample_dir) -> None:
    entities = {e.id: e for e in await make_adapter(ReplayTransport(sample_dir)).discover()}

    assert entities[F + "server"].attributes == {"version": "0.14.1-f4f3cfa"}
    assert entities[F + "camera/front_door"].attributes == {
        "enabled": True,
        "detect_enabled": True,
        "record_enabled": True,
        "width": 1280,
        "height": 720,
        "detect_fps": 5,
    }
    assert entities[F + "camera/porch"].attributes["enabled"] is False
    assert entities[F + "camera/porch"].attributes["detect_enabled"] is False
    assert entities[F + "detector/coral"].attributes == {"type": "edgetpu"}
    assert entities[F + "storage/tmp/cache"].attributes == {"mount_type": "tmpfs"}


async def test_no_attribute_holds_a_url(make_adapter, sample_dir) -> None:
    entities = await make_adapter(ReplayTransport(sample_dir)).discover()

    for entity in entities:
        for value in [entity.name, *entity.attributes.values()]:
            assert "://" not in str(value)
        assert "ffmpeg" not in entity.attributes


async def test_urls_in_scalar_fields_are_never_copied(make_adapter) -> None:
    config = {
        "cameras": {"c1": {"enabled": "rtsp://u:p@192.0.2.9/s", "detect": {"fps": 5}}},
        "detectors": {"d1": {"type": "http://x/y"}},
    }

    entities = {e.id: e for e in await make_adapter(mock(config)).discover()}

    assert entities[F + "camera/c1"].attributes["enabled"] is None
    assert entities[F + "detector/d1"].attributes["type"] is None


async def test_bad_names_and_non_mapping_entries_are_skipped(make_adapter) -> None:
    config = {
        "cameras": {"": {"enabled": True}, "bad": "nope", "good": {}},
        "detectors": {"": {"type": "cpu"}, "bad": [1]},
    }
    stats = {"service": {"storage": {"/": {"mount_type": "ext4"}, "/x": "nope", "/ok": {}}}}

    entities = await make_adapter(mock(config, stats)).discover()

    assert [e.id for e in entities] == [F + "camera/good", F + "server", F + "storage/ok"]
    server = next(e for e in entities if e.kind == "nvr")
    assert server.attributes == {"version": None}


async def test_empty_or_odd_bodies_give_only_the_server(make_adapter) -> None:
    entities = await make_adapter(mock([], "nope")).discover()

    assert [e.id for e in entities] == [F + "server"]


async def test_long_version_is_cut_to_40(make_adapter) -> None:
    stats = {"service": {"version": "0.14." + "9" * 80}}

    entities = await make_adapter(mock({}, stats)).discover()

    assert entities[0].attributes["version"] == ("0.14." + "9" * 80)[:40]
