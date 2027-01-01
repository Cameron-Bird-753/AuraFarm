"""Health tests of the Home Assistant adapter (spec section 3)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from aurafarm_sdk.models import ErrorCode, HealthStatus

OK_ROOT = {"message": "API running."}


def mock(
    root: Any = OK_ROOT, core: Any = None, *, root_status: int = 200, seen: list | None = None
):
    if core is None:
        core = {"version": "2025.12.1", "state": "RUNNING"}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.path == "/api/":
            return httpx.Response(root_status, json=root)
        if request.url.path == "/api/config":
            return httpx.Response(200, json=core)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


async def test_up(make_adapter) -> None:
    health = await make_adapter(mock()).health()

    assert health.status is HealthStatus.UP
    assert health.reason is None
    assert health.detail == "Home Assistant 2025.12.1"


@pytest.mark.parametrize(
    ("core", "detail", "reason"),
    [
        (
            {"version": "2025.1.0", "recovery_mode": True, "safe_mode": True},
            "recovery mode",
            "degraded",
        ),
        ({"version": "2025.1.0", "safe_mode": True}, "safe mode", "degraded"),
        ({"version": "2025.1.0", "state": "NOT_RUNNING"}, "core state NOT_RUNNING", "degraded"),
        ({"version": "2025.1.0", "state": "weird<state>"}, "core state unknown", "degraded"),
        ({"version": "2025.1.0", "state": 5}, "core state unknown", "degraded"),
        ({"version": "2023.12.0", "state": "RUNNING"}, "version 2023.12.0", "unsupported_version"),
        ({"state": "RUNNING"}, "version unknown", "unsupported_version"),
        ({"version": "dev", "state": "RUNNING"}, "version unknown", "unsupported_version"),
        ({"version": 2025}, "version unknown", "unsupported_version"),
    ],
)
async def test_config_cases(make_adapter, core, detail, reason) -> None:
    health = await make_adapter(mock(core=core)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode(reason)
    assert health.detail == detail


async def test_missing_state_is_accepted_on_old_cores(make_adapter) -> None:
    health = await make_adapter(mock(core={"version": "2024.2.1"})).health()

    assert health.status is HealthStatus.UP


async def test_long_values_are_cut_to_32_characters(make_adapter) -> None:
    long_state = "A" * 50
    health = await make_adapter(mock(core={"version": "2025.1", "state": long_state})).health()
    assert health.detail == "core state " + "A" * 32

    long_version = "2025." + "9" * 60
    health = await make_adapter(mock(core={"version": long_version})).health()
    assert health.detail == "Home Assistant " + long_version[:32]

    old = "2000." + "9" * 60
    health = await make_adapter(mock(core={"version": old})).health()
    assert health.detail == "version " + old[:32]


async def test_unauthorized_is_down_auth_failed(make_adapter) -> None:
    health = await make_adapter(mock(root_status=401)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED


async def test_connect_error_is_down_unreachable(make_adapter) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    health = await make_adapter(httpx.MockTransport(handler)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.UNREACHABLE


@pytest.mark.parametrize("root", [[1], {"nope": 1}, "API running."])
async def test_bad_root_body_is_unexpected_response(make_adapter, root) -> None:
    health = await make_adapter(mock(root=root)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "unexpected response"


@pytest.mark.parametrize("error", [LookupError, PermissionError])
async def test_secret_failure_is_down_auth_failed(make_adapter, make_secrets, error) -> None:
    secrets = make_secrets(None, error)

    health = await make_adapter(mock(), secrets=secrets).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert health.detail == "secret 'token' not available"


async def test_request_carries_the_bearer_token_and_it_never_leaks(
    make_adapter, make_secrets, fake_token
) -> None:
    seen: list[httpx.Request] = []
    secrets = make_secrets("  " + fake_token + "\n")
    adapter = make_adapter(mock(seen=seen), secrets=secrets)

    up = await adapter.health()
    assert [r.headers["Authorization"] for r in seen] == [f"Bearer {fake_token}"] * 2
    assert secrets.calls == 1

    failures = [
        await make_adapter(mock(root_status=401)).health(),
        await make_adapter(mock(root=[1])).health(),
        await make_adapter(mock(core={"state": "X"})).health(),
    ]
    for health in [up, *failures]:
        assert fake_token not in health.model_dump_json()


async def test_token_is_read_on_every_call(make_adapter, make_secrets, fake_token) -> None:
    secrets = make_secrets(fake_token)
    adapter = make_adapter(mock(), secrets=secrets)

    await adapter.health()
    await adapter.health()

    assert secrets.calls == 2


async def test_sample_fixtures_replay_to_up(make_adapter, sample_dir) -> None:
    from aurafarm_sdk.fixtures import ReplayTransport

    transport = ReplayTransport(sample_dir)

    health = await make_adapter(transport).health()

    assert transport.unmatched == []
    assert health.status is HealthStatus.UP
    assert health.detail == "Home Assistant 2025.12.1"


@pytest.mark.parametrize(
    "token", ["fake\u2026token", "\ufefffake-token", "fake\ntoken", "Bearer fake"]
)
async def test_token_no_header_can_carry_is_auth_failed(make_adapter, make_secrets, token) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may be sent")

    adapter = make_adapter(httpx.MockTransport(handler), secrets=make_secrets(token))

    health = await adapter.health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert token not in (health.detail or "")
