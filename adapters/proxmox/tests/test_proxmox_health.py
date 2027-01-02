"""Health tests of the Proxmox adapter (spec section 2)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.models import ErrorCode, HealthStatus
from aurafarm_sdk.testing import contract_problems


def mock(version: Any = "8.2.4", nodes: Any = None, *, version_status: int = 200):
    """Return a MockTransport answering the two health paths."""
    if nodes is None:
        nodes = [{"node": "pve-sample", "status": "online"}]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api2/json/version":
            return httpx.Response(version_status, json=version)
        if request.url.path == "/api2/json/nodes":
            return httpx.Response(200, json=nodes)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


def wrap(data: Any) -> dict[str, Any]:
    return {"data": data}


async def test_sample_is_up(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    health = await make_adapter(transport).health()

    assert transport.unmatched == []
    assert health.status is HealthStatus.UP
    assert health.reason is None
    assert health.detail == "Proxmox VE 8.2.4, 1 node(s) online"


async def test_sample_conforms_to_the_contract(make_adapter, loaded, sample_dir) -> None:
    manifest, _ = loaded

    assert await contract_problems(make_adapter(ReplayTransport(sample_dir)), manifest) == []


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_rejected_is_down_auth_failed(make_adapter, fake_token, status) -> None:
    transport = mock(wrap({}), version_status=status)

    health = await make_adapter(transport).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert fake_token not in (health.detail or "")


async def test_connect_error_is_down_unreachable(make_adapter) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    health = await make_adapter(httpx.MockTransport(handler)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.UNREACHABLE


async def test_old_version_is_unsupported(make_adapter) -> None:
    health = await make_adapter(mock(wrap({"version": "7.4-3"}))).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.UNSUPPORTED_VERSION
    assert health.detail == "Proxmox VE 7.4-3 is not supported (needs 8 or later)"


async def test_long_version_is_cut_to_20_characters(make_adapter) -> None:
    health = await make_adapter(mock(wrap({"version": "7." + "9" * 40}))).health()

    assert (
        health.detail == f"Proxmox VE {('7.' + '9' * 40)[:20]} is not supported (needs 8 or later)"
    )


@pytest.mark.parametrize("version", ["abc", "", ".1", 8, None])
async def test_unparseable_version_is_unsupported(make_adapter, version) -> None:
    health = await make_adapter(mock(wrap({"version": version}))).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.UNSUPPORTED_VERSION
    assert health.detail == "unknown Proxmox VE version"


async def test_empty_node_list_is_degraded(make_adapter) -> None:
    health = await make_adapter(mock(wrap({"version": "8.2.4"}), wrap([]))).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "no nodes reported"


async def test_offline_nodes_are_named_sorted(make_adapter) -> None:
    nodes = wrap(
        [
            {"node": "pve-b", "status": "offline"},
            {"node": "pve-a", "status": "unknown"},
            {"node": "pve-c", "status": "online"},
            "junk",
            {"status": "offline"},
        ]
    )

    health = await make_adapter(mock(wrap({"version": "8.2.4"}), nodes)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "nodes not online: pve-a, pve-b"


@pytest.mark.parametrize("version_body", [{"nope": 1}, [1, 2], wrap([])])
async def test_bad_version_envelope_is_degraded(make_adapter, version_body) -> None:
    health = await make_adapter(mock(version_body)).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.reason is ErrorCode.DEGRADED
    assert health.detail == "unexpected response"


async def test_bad_nodes_envelope_is_degraded(make_adapter) -> None:
    health = await make_adapter(mock(wrap({"version": "8.2.4"}), {"nope": 1})).health()

    assert health.status is HealthStatus.DEGRADED
    assert health.detail == "unexpected response"


async def test_missing_secret_is_down_auth_failed(make_adapter, make_secrets) -> None:
    secrets = make_secrets(None)

    health = await make_adapter(mock(), secrets=secrets).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert health.detail == "api_token secret is not configured"


async def test_malformed_token_is_down_and_never_leaked(make_adapter, make_secrets) -> None:
    bad = "secret-looking-value-without-form"

    health = await make_adapter(mock(), secrets=make_secrets(bad)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert health.detail == "api_token must have the form USER@REALM!TOKENID=SECRET"
    assert bad not in health.detail


async def test_token_is_in_no_failure_detail(make_adapter, fake_token) -> None:
    cases = [
        mock(wrap({}), version_status=401),
        mock({"nope": 1}),
        mock(wrap({"version": "7.0"})),
        mock(wrap({"version": "8.1"}), wrap([])),
    ]

    for transport in cases:
        health = await make_adapter(transport).health()
        assert health.status is not HealthStatus.UP
        assert fake_token not in (health.detail or "")
        assert "00000000-0000" not in (health.detail or "")


async def test_secret_access_denied_is_down_auth_failed(make_adapter) -> None:
    class Denied:
        def get(self, name: str) -> str:
            raise PermissionError(name)

    health = await make_adapter(mock(), secrets=Denied()).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert health.detail == "api_token secret is not configured"


@pytest.mark.parametrize("extra", ["\u2026", "\x00"])
async def test_token_no_header_can_carry_is_auth_failed(
    make_adapter, make_secrets, fake_token, extra
) -> None:
    health = await make_adapter(mock(), secrets=make_secrets(fake_token + extra)).health()

    assert health.status is HealthStatus.DOWN
    assert health.reason is ErrorCode.AUTH_FAILED
    assert health.detail == "api_token must have the form USER@REALM!TOKENID=SECRET"
