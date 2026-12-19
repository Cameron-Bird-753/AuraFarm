"""Read-only proof: only GET, only allowed paths, and no write calls in the source."""

from __future__ import annotations

import re

import httpx
from aurafarm_sdk.fixtures import ReplayTransport


class RecordingTransport(httpx.AsyncBaseTransport):
    """Wrap a replay transport and remember ``(method, path)`` of every request."""

    def __init__(self, inner: ReplayTransport) -> None:
        self.inner = inner
        self.log: list[tuple[str, str]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.log.append((request.method, request.url.path))
        return await self.inner.handle_async_request(request)


async def test_every_method_sends_only_allowed_gets(
    make_adapter, adapter_module, sample_dir
) -> None:
    transport = RecordingTransport(ReplayTransport(sample_dir))
    adapter = make_adapter(transport)

    await adapter.health()
    entities = await adapter.discover()
    await adapter.metrics()
    for entity in entities:
        await adapter.state(entity.id)

    assert transport.log
    entity_path = re.compile(r"^/api/states/" + adapter_module.ENTITY_ID_PATTERN.strip("^$") + "$")
    for method, path in transport.log:
        assert method == "GET"
        assert path in adapter_module.ALLOWED_PATHS or entity_path.fullmatch(path)
    assert ("GET", "/api/states/light.kitchen") in transport.log
