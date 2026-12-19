"""Health tests of the Frigate adapter (spec section 3)."""

from __future__ import annotations

import copy
import json
from typing import Any

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.models import ErrorCode, HealthStatus


def fixture_body(sample_dir, name: str) -> Any:
    return json.loads((sample_dir / name).read_text(encoding="utf-8"))["body"]


def mock(stats: Any, config: Any, *, login_status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/login":
            return httpx.Response(login_status, json={})
        if request.url.path == "/api/stats":
            return httpx.Response(200, json=stats)
        if request.url.path == "/api/config":
            return httpx.Response(200, json=config)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


@pytest.fixture
def stats(sample_dir) -> dict[str, Any]:
    return fixture_body(sample_dir, "get__api_stats.json")


@pytest.fixture
def config(sample_dir) -> dict[str, Any]:
    return fixture_body(sample_dir, "get__api_config.json")


async def test_sample_is_up(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    health = await make_adapter(transport).health()

    assert transport.unmatched == []
    assert health.status is HealthStatus.UP
    assert health.reason is None
    assert health.detail == "Frigate 0.14, 2 cameras"


async def test_login_401_is_down_auth_failed(make_adapter, stats, config, fake_password) -> None:
    health = await make_adapter(mock(stats, config, login_status=401)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert fake_password not in health.model_dump_json()


async def test_connection_error_is_down_unreachable(make_adapter) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    health = await make_adapter(httpx.MockTransport(handler)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.UNREACHABLE


async def test_missing_secret_is_down_auth_failed(
    make_adapter, make_secrets, stats, config
) -> None:
    health = await make_adapter(mock(stats, config), secrets=make_secrets(None)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED


async def test_old_version_is_unsupported(make_adapter, stats, config) -> None:
    stats["service"]["version"] = "0.13.2-abc"

    health = await make_adapter(mock(stats, config)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.UNSUPPORTED_VERSION
    assert health.detail == "Frigate 0.13 is not supported (needs 0.14 or later)"


@pytest.mark.parametrize("version", ["abc", "", "14", None, 0.14])
async def test_unparseable_version_is_unsupported(make_adapter, stats, config, version) -> None:
    stats["service"]["version"] = version

    health = await make_adapter(mock(stats, config)).health()

    assert health.reason is ErrorCode.UNSUPPORTED_VERSION
    assert health.detail == "unknown Frigate version"


async def test_missing_service_block_is_unsupported(make_adapter, config) -> None:
    health = await make_adapter(mock({"cameras": {}}, config)).health()

    assert health.reason is ErrorCode.UNSUPPORTED_VERSION


async def test_newer_major_is_up(make_adapter, stats, config) -> None:
    stats["service"]["version"] = "1.2.0"

    health = await make_adapter(mock(stats, config)).health()

    assert health.status is HealthStatus.UP
    assert health.detail == "Frigate 1.2, 2 cameras"


@pytest.mark.parametrize("fps", [0, 0.0, -1, "5", None, True])
async def test_camera_without_fps_is_counted(make_adapter, stats, config, fps) -> None:
    stats["cameras"]["front_door"]["camera_fps"] = fps

    health = await make_adapter(mock(stats, config)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "1 of 2 cameras without frames"


async def test_camera_missing_from_stats_is_counted(make_adapter, stats, config) -> None:
    del stats["cameras"]["back_yard"]

    health = await make_adapter(mock(stats, config)).health()

    assert health.detail == "1 of 2 cameras without frames"
    assert "back_yard" not in health.detail


async def test_all_cameras_without_frames(make_adapter, config) -> None:
    stats = {"service": {"version": "0.14.1"}}

    health = await make_adapter(mock(stats, config)).health()

    assert health.detail == "2 of 2 cameras without frames"


async def test_disabled_camera_is_not_counted(make_adapter, stats, config) -> None:
    config = copy.deepcopy(config)
    assert config["cameras"]["porch"]["enabled"] is False
    assert "porch" not in stats["cameras"]

    health = await make_adapter(mock(stats, config)).health()

    assert health.status is HealthStatus.UP


async def test_camera_without_enabled_key_counts_as_enabled(make_adapter, stats) -> None:
    config = {"cameras": {"front_door": {}, "back_yard": {}, "extra": {}}}

    health = await make_adapter(mock(stats, config)).health()

    assert health.detail == "1 of 3 cameras without frames"


@pytest.mark.parametrize(
    "config",
    [
        {"cameras": {}},
        {"cameras": {"porch": {"enabled": False}}},
        {"cameras": "nope"},
        {},
        [],
    ],
)
async def test_no_enabled_cameras_is_degraded(make_adapter, stats, config) -> None:
    health = await make_adapter(mock(stats, config)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "no enabled cameras"
