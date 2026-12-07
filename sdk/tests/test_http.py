"""Tests for the shared adapter HTTP client."""

from __future__ import annotations

import ssl
from datetime import UTC, datetime

import httpx
import pytest
from aurafarm_sdk.http import (
    AdapterHttpError,
    HttpConfig,
    get_json,
    health_from_error,
    make_client,
    ssl_context,
)
from aurafarm_sdk.models import ErrorCode, HealthStatus

BASE = {"http": {"base_url": "https://lab.example"}}


def test_https_base_url_is_accepted() -> None:
    cfg = HttpConfig.from_config(BASE)

    assert cfg.base_url == "https://lab.example"
    assert cfg.ca_bundle is None
    assert cfg.allow_http is False
    assert cfg.timeout == 10.0


def test_http_base_url_is_refused_without_allow_http() -> None:
    with pytest.raises(ValueError, match="https://"):
        HttpConfig.from_config({"http": {"base_url": "http://lab.example"}})


def test_http_base_url_is_accepted_with_allow_http() -> None:
    cfg = HttpConfig.from_config({"http": {"base_url": "http://lab.example", "allow_http": True}})

    assert cfg.allow_http is True
    assert cfg.base_url == "http://lab.example"


def test_non_http_scheme_is_refused() -> None:
    with pytest.raises(ValueError, match="https://"):
        HttpConfig.from_config({"http": {"base_url": "ftp://lab.example"}})


@pytest.mark.parametrize(
    ("key", "value"),
    [("verify", False), ("insecure", True), ("verify_tls", False)],
)
def test_tls_off_switches_are_refused_as_unknown_keys(key: str, value: bool) -> None:
    with pytest.raises(ValueError, match=key):
        HttpConfig.from_config({"http": {"base_url": "https://lab.example", key: value}})


def test_missing_http_block_is_a_clear_error() -> None:
    with pytest.raises(ValueError, match="'http' block"):
        HttpConfig.from_config({})


def test_missing_ca_bundle_file_is_a_clear_error(tmp_path) -> None:
    missing = tmp_path / "ca.pem"

    with pytest.raises(ValueError, match="ca_bundle"):
        HttpConfig.from_config({"http": {"base_url": "https://lab.example", "ca_bundle": missing}})


@pytest.mark.parametrize("timeout", [0, 0.0, -1, 60.1, 61])
def test_timeout_outside_bounds_is_refused(timeout: float) -> None:
    with pytest.raises(ValueError):
        HttpConfig.from_config({"http": {"base_url": "https://lab.example", "timeout": timeout}})


def test_timeout_of_60_is_accepted() -> None:
    cfg = HttpConfig.from_config({"http": {"base_url": "https://lab.example", "timeout": 60}})

    assert cfg.timeout == 60.0


def test_ssl_context_without_bundle_uses_default_context(monkeypatch) -> None:
    sentinel = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    calls: list[dict[str, object]] = []

    def fake_create_default_context(**kwargs: object) -> ssl.SSLContext:
        calls.append(kwargs)
        return sentinel

    monkeypatch.setattr(ssl, "create_default_context", fake_create_default_context)

    assert ssl_context(HttpConfig.from_config(BASE)) is sentinel
    assert calls == [{}]


def test_ssl_context_with_bundle_passes_cafile(monkeypatch, tmp_path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("-----BEGIN CERTIFICATE-----\n")
    sentinel = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    calls: list[dict[str, object]] = []

    def fake_create_default_context(**kwargs: object) -> ssl.SSLContext:
        calls.append(kwargs)
        return sentinel

    monkeypatch.setattr(ssl, "create_default_context", fake_create_default_context)
    cfg = HttpConfig.from_config(
        {"http": {"base_url": "https://lab.example", "ca_bundle": str(bundle)}}
    )

    assert ssl_context(cfg) is sentinel
    assert calls == [{"cafile": str(bundle)}]


def test_make_client_verifies_tls_and_does_not_follow_redirects(monkeypatch) -> None:
    sentinel = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    captured: dict[str, object] = {}

    class FakeAsyncClient:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr("aurafarm_sdk.http.ssl_context", lambda cfg: sentinel)
    cfg = HttpConfig.from_config(BASE)

    make_client(cfg, headers={"X-Test": "1"})

    assert captured["verify"] is sentinel
    assert captured["follow_redirects"] is False
    assert captured["base_url"] == "https://lab.example"
    assert captured["timeout"] == 10.0
    assert captured["headers"] == {"X-Test": "1"}


def mock_client(handler, *, headers: dict[str, str] | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="https://lab.example",
        headers=headers,
        transport=httpx.MockTransport(handler),
    )


async def test_get_json_returns_the_parsed_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/api/status"
        return httpx.Response(200, json={"status": "ok"})

    async with mock_client(handler) as client:
        assert await get_json(client, "/api/status") == {"status": "ok"}


async def test_connect_error_maps_to_unreachable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with mock_client(handler) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status")

    assert excinfo.value.code == ErrorCode.UNREACHABLE
    assert excinfo.value.detail == "ConnectError"


async def test_timeout_maps_to_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow")

    async with mock_client(handler) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status")

    assert excinfo.value.code == ErrorCode.TIMEOUT
    assert excinfo.value.detail == "ReadTimeout"


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failures_map_to_auth_failed(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    async with mock_client(handler) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status")

    assert excinfo.value.code == ErrorCode.AUTH_FAILED
    assert excinfo.value.detail == f"HTTP {status}"


async def test_rate_limit_maps_to_rate_limited() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    async with mock_client(handler) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status")

    assert excinfo.value.code == ErrorCode.RATE_LIMITED
    assert excinfo.value.detail == "HTTP 429"


async def test_server_error_maps_to_degraded_with_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="ignored body")

    async with mock_client(handler) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status")

    assert excinfo.value.code == ErrorCode.DEGRADED
    assert excinfo.value.detail == "HTTP 500"


async def test_non_json_body_maps_to_degraded_invalid_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    async with mock_client(handler) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status")

    assert excinfo.value.code == ErrorCode.DEGRADED
    assert excinfo.value.detail == "invalid JSON"


async def test_token_in_header_and_query_never_appears_in_the_error() -> None:
    token = "s3cr3t-token-value"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {token}"
        assert request.url.params["token"] == token
        return httpx.Response(500, text=f"the token was {token}")

    async with mock_client(handler, headers={"Authorization": f"Bearer {token}"}) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/status", params={"token": token})

    err = excinfo.value
    assert err.detail == "HTTP 500"
    assert token not in err.detail
    assert token not in str(err)
    assert "Authorization" not in str(err)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (ErrorCode.UNREACHABLE, HealthStatus.DOWN),
        (ErrorCode.TIMEOUT, HealthStatus.DOWN),
        (ErrorCode.AUTH_FAILED, HealthStatus.DOWN),
        (ErrorCode.RATE_LIMITED, HealthStatus.DEGRADED),
        (ErrorCode.DEGRADED, HealthStatus.DEGRADED),
        (ErrorCode.UNSUPPORTED_VERSION, HealthStatus.DEGRADED),
    ],
)
def test_health_from_error_maps_the_code_to_a_status(
    code: ErrorCode, expected: HealthStatus
) -> None:
    before = datetime.now(UTC)

    health = health_from_error(AdapterHttpError(code, "some detail"))

    after = datetime.now(UTC)
    assert health.status == expected
    assert health.reason == code
    assert health.detail == "some detail"
    assert health.checked_at.tzinfo == UTC
    assert before <= health.checked_at <= after
