"""Read-only proof: only GET, only allowed paths, and no write calls in the source."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import httpx
from aurafarm_sdk.fixtures import ReplayTransport

ADAPTER_PY = Path(__file__).resolve().parents[1] / "adapter.py"

FORBIDDEN_CALLS = {"post", "put", "patch", "delete", "request", "send", "stream"}
FORBIDDEN_PREFIXES = ("/api/services", "/api/template", "/api/events", "/api/config/")


class RecordingTransport(httpx.AsyncBaseTransport):
    """Wrap a replay transport and remember ``(method, path)`` of every request."""

    def __init__(self, inner: ReplayTransport) -> None:
        self.inner = inner
        self.log: list[tuple[str, str]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.log.append((request.method, request.url.path))
        return await self.inner.handle_async_request(request)


def scan_source(source: str) -> list[str]:
    """Return the problems of ``source``: non-GET client calls and forbidden path strings."""
    problems: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in FORBIDDEN_CALLS
        ):
            problems.append(f"line {node.lineno}: call .{node.func.attr}(")
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.startswith(FORBIDDEN_PREFIXES)
        ):
            problems.append(f"line {node.lineno}: path {node.value!r}")
    return problems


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
    entity_re = re.compile(adapter_module.ENTITY_ID_PATTERN)
    for method, path in transport.log:
        assert method == "GET"
        assert path in adapter_module.ALLOWED_PATHS or (
            path.startswith("/api/states/") and entity_re.fullmatch(path[len("/api/states/") :])
        )
    assert ("GET", "/api/states/light.kitchen") in transport.log


def test_adapter_source_has_no_write_calls_or_forbidden_paths() -> None:
    assert scan_source(ADAPTER_PY.read_text(encoding="utf-8")) == []


def test_scan_passes_clean_source() -> None:
    assert scan_source("x = client.get('/api/states')\ny = d.get('a')\n") == []


def test_scan_flags_each_forbidden_call() -> None:
    for name in sorted(FORBIDDEN_CALLS):
        problems = scan_source(f"client.{name}('/api/states')\n")
        assert problems == [f"line 1: call .{name}("]


def test_scan_flags_each_forbidden_path() -> None:
    for prefix in FORBIDDEN_PREFIXES:
        source = f"PATH = '{prefix}x'\n"
        assert scan_source(source) == [f"line 1: path '{prefix}x'"]
    assert scan_source('s = "/api/services/light/turn_on"\n')
