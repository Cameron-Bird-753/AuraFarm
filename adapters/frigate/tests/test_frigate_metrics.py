"""Metrics tests of the Frigate adapter (spec section 6)."""

from __future__ import annotations

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport

F = "frigate:sample:"


async def test_sample_metrics(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    metrics = await make_adapter(transport).metrics()

    assert transport.unmatched == []
    got = [(m.entity_id, m.name, m.value, m.unit) for m in metrics]
    cam = lambda n, ev: [  # noqa: E731
        (F + f"camera/{n}", "camera_fps", 5.0, "fps"),
        (F + f"camera/{n}", "detection_fps", 1.0, "fps"),
        (F + f"camera/{n}", "events_retained", ev, None),
        (F + f"camera/{n}", "process_fps", 5.0, "fps"),
    ]
    assert got == [
        *cam("back_yard", 2.0),
        *cam("front_door", 4.0),
        (F + "detector/coral", "inference_speed", 8.5, "ms"),
        (F + "storage/media/frigate/clips", "storage_total", 500000.0, "MiB"),
        (F + "storage/media/frigate/clips", "storage_used", 100000.0, "MiB"),
        (F + "storage/media/frigate/recordings", "storage_total", 1000000.0, "MiB"),
        (F + "storage/media/frigate/recordings", "storage_used", 250000.5, "MiB"),
        (F + "storage/tmp/cache", "storage_total", 1024.0, "MiB"),
        (F + "storage/tmp/cache", "storage_used", 128.0, "MiB"),
    ]


async def test_bad_rows_and_values_are_skipped(make_adapter) -> None:
    stats = {"cameras": {"c": {"camera_fps": True, "process_fps": "5", "detection_fps": 1}}}
    summary = [{"camera": "c", "count": True}, {"camera": 5, "count": 1}, "junk", {"camera": "c"}]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/stats":
            return httpx.Response(200, json=stats)
        if request.url.path == "/api/events/summary":
            return httpx.Response(200, json=summary)
        return httpx.Response(200, json={})

    metrics = await make_adapter(httpx.MockTransport(handler)).metrics()

    assert [(m.name, m.value) for m in metrics] == [("detection_fps", 1.0)]


def _transport(stats, summary) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/stats":
            return httpx.Response(200, json=stats)
        if request.url.path == "/api/events/summary":
            return httpx.Response(200, json=summary)
        return httpx.Response(200, json={})

    return httpx.MockTransport(handler)


@pytest.mark.parametrize("summary", [{"a": 1}, "nope", None])
async def test_non_list_summary_keeps_the_other_metrics(make_adapter, summary) -> None:
    stats = {"detectors": {"d": {"inference_speed": 3}}}

    metrics = await make_adapter(_transport(stats, summary)).metrics()

    assert [(m.name, m.value) for m in metrics] == [("inference_speed", 3.0)]


async def test_bool_or_missing_detector_and_storage_values_are_skipped(make_adapter) -> None:
    stats = {
        "detectors": {"d1": {"inference_speed": True}, "d2": {}},
        "service": {"storage": {"/a": {"used": True, "total": None}, "/b": {"used": 1}}},
    }

    metrics = await make_adapter(_transport(stats, [])).metrics()

    assert [(m.entity_id, m.name, m.value) for m in metrics] == [
        (F + "storage/b", "storage_used", 1.0)
    ]
