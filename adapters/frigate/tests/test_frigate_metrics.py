"""Metrics tests of the Frigate adapter (spec section 6)."""

from __future__ import annotations

import httpx
from aurafarm_sdk.fixtures import ReplayTransport

F = "frigate:sample:"


async def test_sample_metrics(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    metrics = await make_adapter(transport).metrics()

    assert transport.unmatched == []
    got = {(m.entity_id, m.name): (m.value, m.unit) for m in metrics}
    assert got[(F + "camera/front_door", "events_retained")] == (4.0, None)
    assert got[(F + "camera/back_yard", "events_retained")] == (2.0, None)
    assert got[(F + "camera/front_door", "camera_fps")] == (5.0, "fps")
    assert got[(F + "detector/coral", "inference_speed")] == (8.5, "ms")
    assert got[(F + "storage/tmp/cache", "storage_used")] == (128.0, "MiB")
    keys = [(m.entity_id, m.name) for m in metrics]
    assert keys == sorted(keys)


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
