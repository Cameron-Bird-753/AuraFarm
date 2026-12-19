"""Guards: the login is the only POST, fixtures never hold stream credentials."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
from aurafarm_sdk.fixtures import ReplayTransport, fixture_filename

ADAPTER_PY = Path(__file__).resolve().parents[1] / "adapter.py"
HTTP_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "http"

FORBIDDEN = (".put(", ".patch(", ".delete(", ".request(", ".stream(", ".send(")

#: ``<scheme>://<userinfo>@`` inside a string value.
_USERINFO_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://([^/@\s]+)@")
_ALLOWED_USERINFO = {"*:*", "<redacted>"}


class RecordingTransport(httpx.AsyncBaseTransport):
    """Record ``(method, path)``; optionally answer the first GET with 401 (forced re-login)."""

    def __init__(self, inner: ReplayTransport, *, expire_first_get: bool = False) -> None:
        self.inner = inner
        self.expire = expire_first_get
        self.log: list[tuple[str, str]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.log.append((request.method, request.url.path))
        if self.expire and request.method == "GET":
            self.expire = False
            return httpx.Response(401, json={"message": "expired"}, request=request)
        return await self.inner.handle_async_request(request)


def scan_userinfo(root: Path) -> list[str]:
    """Return ``file: userinfo`` for every JSON string with URL credentials under ``root``."""
    problems: list[str] = []

    def walk(value: object, name: str) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item, name)
        elif isinstance(value, list):
            for item in value:
                walk(item, name)
        elif isinstance(value, str):
            for match in _USERINFO_RE.finditer(value):
                if match.group(1) not in _ALLOWED_USERINFO:
                    problems.append(f"{name}: credentials in a URL")

    for path in sorted(root.rglob("*.json")):
        walk(json.loads(path.read_text(encoding="utf-8")), path.name)
    return problems


async def test_login_is_the_only_post_even_with_a_relogin(make_adapter, sample_dir) -> None:
    transport = RecordingTransport(ReplayTransport(sample_dir), expire_first_get=True)

    adapter = make_adapter(transport)

    health = await adapter.health()
    entities = await adapter.discover()
    for entity in entities:
        await adapter.state(entity.id)
    await adapter.metrics()

    assert health.status.value == "up"
    assert entities
    posts = [entry for entry in transport.log if entry[0] != "GET"]
    assert posts == [("POST", "/api/login")] * 2
    assert transport.log.count(("GET", "/api/stats")) > 2


def test_source_has_one_post_and_no_other_write_call() -> None:
    source = ADAPTER_PY.read_text(encoding="utf-8")

    assert source.count(".post(") == 1
    for name in FORBIDDEN:
        assert name not in source


def test_sample_fixtures_hold_no_stream_credentials() -> None:
    assert scan_userinfo(HTTP_DIR) == []


def test_scan_passes_a_clean_file(tmp_path: Path) -> None:
    clean = {"a": "rtsp://*:*@192.0.2.10:554/s", "b": ["http://<redacted>@x/y", "https://host/p"]}
    (tmp_path / "clean.json").write_text(json.dumps(clean), encoding="utf-8")

    assert scan_userinfo(tmp_path) == []


def test_scan_flags_a_leaking_file(tmp_path: Path) -> None:
    leak = {
        "cameras": {"c": {"ffmpeg": {"inputs": [{"path": "rtsp://admin:hunter2@192.0.2.9/s"}]}}}
    }
    sub = tmp_path / "nvr"
    sub.mkdir()
    (sub / "get__api_config.json").write_text(json.dumps(leak), encoding="utf-8")

    problems = scan_userinfo(tmp_path)

    assert problems == ["get__api_config.json: credentials in a URL"]
    assert "hunter2" not in problems[0]


def test_sample_file_names_match_fixture_filename() -> None:
    files = sorted((HTTP_DIR / "sample").glob("*.json"))
    assert files
    for path in files:
        fixture = json.loads(path.read_text(encoding="utf-8"))
        expected = fixture_filename(
            str(fixture["method"]).lower(), fixture["path"], fixture.get("query") or None
        )
        assert path.name == expected
