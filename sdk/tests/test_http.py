"""Tests for the shared adapter HTTP client."""

from __future__ import annotations

import ssl

import httpx
import pytest
from aurafarm_sdk.http import HttpConfig, make_client, ssl_context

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
