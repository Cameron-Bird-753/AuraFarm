"""Real handshakes in memory against made-up certificates: what a CA file allows, and what not."""

from __future__ import annotations

import ssl
from pathlib import Path

import httpx
import pytest
from aurafarm_sdk.http import HttpConfig, make_client, ssl_context

DATA = Path(__file__).parent / "data" / "tls"


def _shake(config: HttpConfig, certificate: str, name: str) -> None:
    """Connect to a server with ``certificate``; raises what a client would get."""
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(DATA / certificate, DATA / "test-key.pem")
    to_server, to_client = ssl.MemoryBIO(), ssl.MemoryBIO()
    client = ssl_context(config).wrap_bio(to_client, to_server, server_hostname=name)
    server = server_context.wrap_bio(to_server, to_client, server_side=True)
    for _ in range(4):
        for side in (client, server):
            try:
                side.do_handshake()
            except ssl.SSLWantReadError:
                continue
    client.getpeercert()


def _config(ca: str | None) -> HttpConfig:
    return HttpConfig(base_url="https://pve.test", ca_bundle=None if ca is None else DATA / ca)


def test_a_ca_without_key_usage_as_proxmox_makes_it_is_accepted() -> None:
    _shake(_config("ca.pem"), "server.pem", "pve.test")
    assert not ssl_context(_config("ca.pem")).verify_flags & ssl.VERIFY_X509_STRICT


@pytest.mark.parametrize(
    ("ca", "certificate", "name", "codes"),
    [
        ("other-ca.pem", "server.pem", "pve.test", {18, 19, 20, 21, 7}),
        (None, "server.pem", "pve.test", {18, 19, 20, 21}),
        ("ca.pem", "server.pem", "other.test", {62}),
        ("ca.pem", "expired.pem", "pve.test", {10}),
        ("nameless.pem", "nameless.pem", "nvr.test", {62}),
    ],
)
def test_chain_name_and_dates_are_still_checked(
    ca: str | None, certificate: str, name: str, codes: set[int]
) -> None:
    with pytest.raises(ssl.SSLCertVerificationError) as error:
        _shake(_config(ca), certificate, name)
    assert error.value.verify_code in codes


def test_without_a_ca_file_the_checks_stay_as_python_has_them() -> None:
    assert ssl_context(_config(None)).verify_flags == ssl.create_default_context().verify_flags


async def test_a_system_proxy_never_sees_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    url = httpx.URL("https://pve.test")
    async with make_client(_config(None)) as client:
        assert client._transport_for_url(url) is client._transport
