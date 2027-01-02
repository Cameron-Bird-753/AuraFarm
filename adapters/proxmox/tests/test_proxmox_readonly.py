"""Read-only proof: the adapter sends only GET and its source has no write calls."""

from __future__ import annotations

from pathlib import Path

import httpx
from aurafarm_sdk.fixtures import ReplayTransport

ADAPTER_PY = Path(__file__).resolve().parents[1] / "adapter.py"

FORBIDDEN = (".post(", ".put(", ".patch(", ".delete(", ".request(", ".stream(", ".send(")


class RecordingTransport(httpx.AsyncBaseTransport):
    """Wrap a replay transport and remember every request method."""

    def __init__(self, inner: ReplayTransport) -> None:
        self.inner = inner
        self.methods: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.methods.append(request.method)
        return await self.inner.handle_async_request(request)


async def test_only_get_requests_are_sent(make_adapter, sample_dir) -> None:
    transport = RecordingTransport(ReplayTransport(sample_dir))
    adapter = make_adapter(transport)

    await adapter.health()
    entities = await adapter.discover()
    for entity in entities:
        await adapter.state(entity.id)
    await adapter.metrics()
    await adapter.activity()

    assert transport.methods
    assert set(transport.methods) == {"GET"}


def test_adapter_source_has_no_write_calls() -> None:
    source = ADAPTER_PY.read_text(encoding="utf-8")

    for name in FORBIDDEN:
        assert name not in source
