"""Config and session tests of the Frigate adapter (spec sections 1 and 2)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.manifest import Capability
from aurafarm_sdk.models import ErrorCode

HTTPS = {"base_url": "https://frigate.example.invalid:8971"}


class Server:
    """A MockTransport handler: logs requests, sets a cookie on login, can force 401s."""

    def __init__(self, *, login_status: int = 200, get_401s: int = 0, always_401: bool = False):
        self.login_status = login_status
        self.get_401s = get_401s
        self.always_401 = always_401
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            if self.login_status != 200:
                return httpx.Response(self.login_status, json={"message": "nope"})
            return httpx.Response(
                200, json={"message": "ok"}, headers={"Set-Cookie": "frigate_token=cookie-value-1"}
            )
        if self.always_401 or self.get_401s > 0:
            self.get_401s -= 1
            return httpx.Response(401, json={"message": "unauthorized"})
        return httpx.Response(200, json={"ok": True})

    @property
    def methods(self) -> list[str]:
        return [r.method for r in self.requests]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)


def test_manifest_and_class(loaded) -> None:
    manifest, adapter_class = loaded

    assert manifest.id == "frigate"
    assert manifest.entrypoint == "adapter:FrigateAdapter"
    assert manifest.multi_instance is True
    assert manifest.secrets == ["username", "password"]
    assert manifest.supported_versions == ">=0.14"
    assert Capability.HEALTH in manifest.capabilities
    assert adapter_class.__name__ == "FrigateAdapter"
    assert adapter_class.adapter_id == "frigate"


def test_unknown_top_level_key_is_refused_and_named(make_adapter) -> None:
    with pytest.raises(ValueError, match="insecure"):
        make_adapter(config={"http": HTTPS, "insecure": True})


@pytest.mark.parametrize("allow_http", [False, True])
def test_http_base_url_is_refused_even_with_allow_http(make_adapter, allow_http) -> None:
    config = {"http": {"base_url": "http://frigate.example.invalid:5000", "allow_http": allow_http}}

    with pytest.raises(ValueError, match="https base_url"):
        make_adapter(config=config)


def test_verify_key_is_refused(make_adapter) -> None:
    with pytest.raises(ValueError, match="verify"):
        make_adapter(config={"http": {**HTTPS, "verify": False}})


def test_missing_http_block_is_refused(make_adapter) -> None:
    with pytest.raises(ValueError, match="http"):
        make_adapter(config={})


def test_existing_ca_bundle_is_accepted(make_adapter, tmp_path: Path) -> None:
    pem = tmp_path / "ca.pem"
    pem.write_text("not a real certificate\n", encoding="utf-8")

    adapter = make_adapter(config={"http": {**HTTPS, "ca_bundle": str(pem)}})

    assert adapter._client is None


def test_missing_ca_bundle_is_refused(make_adapter, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ca_bundle"):
        make_adapter(config={"http": {**HTTPS, "ca_bundle": str(tmp_path / "missing.pem")}})


async def test_constructor_reads_no_secret_and_makes_no_client(make_adapter, good_secrets) -> None:
    adapter = make_adapter(secrets=good_secrets)

    assert good_secrets.calls == 0
    assert adapter._client is None


async def test_login_sends_json_and_cookie_is_reused(
    make_adapter, fake_password, good_secrets
) -> None:
    server = Server()
    adapter = make_adapter(server.transport(), secrets=good_secrets)

    await adapter._get("/api/stats")
    await adapter._get("/api/config")
    await adapter.aclose()

    login, first, second = server.requests
    assert (login.method, login.url.path) == ("POST", "/api/login")
    assert json.loads(login.content) == {"user": "aurafarm-user", "password": fake_password}
    assert "cookie" not in login.headers
    assert first.headers["cookie"] == "frigate_token=cookie-value-1"
    assert second.headers["cookie"] == "frigate_token=cookie-value-1"
    assert server.methods == ["POST", "GET", "GET"]


async def test_one_client_is_kept_between_calls(make_adapter) -> None:
    server = Server()
    adapter = make_adapter(server.transport())

    await adapter._get("/api/stats")
    client = adapter._client
    await adapter._get("/api/stats")

    assert adapter._client is client
    assert server.methods == ["POST", "GET", "GET"]
    await adapter.aclose()
    assert adapter._client is None


async def test_one_401_triggers_exactly_one_relogin_and_retry(make_adapter) -> None:
    server = Server(get_401s=1)
    adapter = make_adapter(server.transport())

    body = await adapter._get("/api/stats")

    assert body == {"ok": True}
    assert server.methods == ["POST", "GET", "POST", "GET"]


async def test_lasting_401_stops_after_two_logins(make_adapter) -> None:
    server = Server(always_401=True)
    adapter = make_adapter(server.transport())

    with pytest.raises(AdapterHttpError) as info:
        await adapter._get("/api/stats")

    assert info.value.code is ErrorCode.AUTH_FAILED
    assert server.methods == ["POST", "GET", "POST", "GET"]


async def test_concurrent_calls_log_in_once(make_adapter) -> None:
    server = Server()
    adapter = make_adapter(server.transport())

    await asyncio.gather(*(adapter._get("/api/stats") for _ in range(4)))

    assert server.methods.count("POST") == 1
    assert server.methods.count("GET") == 4


@pytest.mark.parametrize("error", [LookupError, PermissionError])
async def test_missing_secret_fails_before_any_request(make_adapter, make_secrets, error) -> None:
    server = Server()
    adapter = make_adapter(server.transport(), secrets=make_secrets(None, error))

    with pytest.raises(AdapterHttpError) as info:
        await adapter._get("/api/stats")

    assert info.value.code is ErrorCode.AUTH_FAILED
    assert info.value.detail == "frigate username or password secret is not configured"
    assert server.requests == []


async def test_only_one_secret_missing_fails_before_any_request(make_adapter, make_secrets) -> None:
    server = Server()
    adapter = make_adapter(server.transport(), secrets=make_secrets({"username": "u"}))

    with pytest.raises(AdapterHttpError):
        await adapter._get("/api/stats")

    assert server.requests == []


@pytest.mark.parametrize(
    ("status", "code", "detail"),
    [
        (400, ErrorCode.AUTH_FAILED, "login failed"),
        (401, ErrorCode.AUTH_FAILED, "login failed"),
        (403, ErrorCode.AUTH_FAILED, "login failed"),
        (429, ErrorCode.RATE_LIMITED, "HTTP 429"),
        (500, ErrorCode.DEGRADED, "HTTP 500"),
    ],
)
async def test_login_error_mapping_never_leaks_the_password(
    make_adapter, fake_password, status, code, detail
) -> None:
    adapter = make_adapter(Server(login_status=status).transport())

    with pytest.raises(AdapterHttpError) as info:
        await adapter._get("/api/stats")

    assert info.value.code is code
    assert info.value.detail == detail
    assert fake_password not in str(info.value)
    assert "aurafarm-user" not in str(info.value)


async def test_login_timeout_and_transport_errors(make_adapter, fake_password) -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(AdapterHttpError) as info:
        await make_adapter(httpx.MockTransport(timeout))._get("/api/stats")
    assert info.value.code is ErrorCode.TIMEOUT

    with pytest.raises(AdapterHttpError) as info:
        await make_adapter(httpx.MockTransport(refused))._get("/api/stats")
    assert info.value.code is ErrorCode.UNREACHABLE
    assert info.value.detail == "ConnectError"
    assert fake_password not in str(info.value)


async def test_failed_login_is_retried_on_the_next_call(make_adapter) -> None:
    server = Server(login_status=401)
    adapter = make_adapter(server.transport())

    for _ in range(2):
        with pytest.raises(AdapterHttpError):
            await adapter._get("/api/stats")

    assert server.methods == ["POST", "POST"]
