"""Tests for the request checks on writes, with login off (``docs/decisions/local-writes.md``).

Login can only be off on a loopback address, so the tests of other addresses keep it on.
"""

from __future__ import annotations

import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from fastapi import APIRouter
from fastapi.testclient import TestClient

LOCAL = "http://127.0.0.1:8470"


def _client(
    host: str = "127.0.0.1", base_url: str = LOCAL, peer: str = "127.0.0.1", auth: str = "off"
) -> TestClient:
    app = create_app(Settings(host=host, auth=auth))
    router = APIRouter()

    @router.api_route("/api/probe", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
    def probe() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(router)
    return TestClient(app, base_url=base_url, client=(peer, 50000))


JSON = {"Content-Type": "application/json"}


@pytest.mark.parametrize(
    "origin", [None, "http://127.0.0.1:5173", "http://localhost:5173", "http://[::1]:8470"]
)
def test_local_json_writes_pass(origin: str | None) -> None:
    headers = JSON if origin is None else {**JSON, "Origin": origin}

    assert _client().post("/api/probe", headers=headers, content="{}").status_code == 200


@pytest.mark.parametrize("host", ["localhost:5173", "[::1]:8470"])
def test_other_loopback_host_names_pass(host: str) -> None:
    response = _client().post("/api/probe", headers={**JSON, "Host": host}, content="{}")

    assert response.status_code == 200


def test_refused_when_bound_to_a_non_loopback_address() -> None:
    client = _client(host="0.0.0.0", auth="on")

    assert client.post("/api/probe", headers=JSON, content="{}").status_code == 403


@pytest.mark.parametrize(
    "host", ["hub.lan", "192.168.1.5:8470", "127.0.0.1.evil.example", "localhost@evil", ""]
)
def test_refused_for_a_foreign_host_header(host: str) -> None:
    response = _client().post("/api/probe", headers={**JSON, "Host": host}, content="{}")

    assert response.status_code == 403


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/x-www-form-urlencoded"])
def test_refused_without_json_content_type(content_type: str | None) -> None:
    headers = {} if content_type is None else {"Content-Type": content_type}

    assert _client().post("/api/probe", headers=headers, content="{}").status_code == 403


@pytest.mark.parametrize(
    "origin",
    ["http://evil.example", "null", "http://127.0.0.1.evil.example", "file://", "http://["],
)
def test_refused_for_a_foreign_origin(origin: str) -> None:
    response = _client().post("/api/probe", headers={**JSON, "Origin": origin}, content="{}")

    assert response.status_code == 403


@pytest.mark.parametrize("method", ["PATCH", "PUT", "DELETE"])
def test_every_write_method_is_guarded(method: str) -> None:
    client = _client()

    assert client.request(method, "/api/probe").status_code == 403
    assert client.request(method, "/api/probe", headers=JSON, content="{}").status_code == 200


def test_reads_are_open_with_login_off() -> None:
    client = _client(base_url="http://hub.lan")

    assert client.get("/api/probe", headers={"Origin": "http://evil.example"}).status_code == 200


def test_reads_need_a_session_with_login_on(sign_in) -> None:
    client = _client(host="0.0.0.0", base_url="http://hub.lan", auth="on")
    sign_in(client)
    client.cookies.clear()

    response = client.get("/api/probe")

    assert response.status_code == 401
    assert response.json() == {"detail": "sign in"}


@pytest.mark.parametrize("peer", ["::1", "127.0.0.5", "::ffff:127.0.0.1"])
def test_loopback_peers_pass(peer: str) -> None:
    assert _client(peer=peer).post("/api/probe", headers=JSON, content="{}").is_success


@pytest.mark.parametrize(
    "peer", ["192.168.1.20", "::ffff:192.168.1.20", "2001:db8::1", "testclient"]
)
def test_refused_for_a_client_elsewhere_whatever_it_claims(peer: str) -> None:
    response = _client(peer=peer).post("/api/probe", headers=JSON, content="{}")

    assert response.status_code == 403


@pytest.mark.parametrize("host", ["localhost", "::1"])
def test_other_loopback_bind_addresses_allow_writes(host: str) -> None:
    assert _client(host=host).post("/api/probe", headers=JSON, content="{}").is_success


def test_a_content_type_with_a_charset_passes() -> None:
    headers = {"Content-Type": "application/json; charset=utf-8"}

    assert _client().post("/api/probe", headers=headers, content="{}").is_success
