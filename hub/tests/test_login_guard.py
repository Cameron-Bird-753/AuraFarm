"""Tests for the session and role checks on every route (auth-spec section 4)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from aurafarm_hub.api.guard import PUBLIC_ROUTES
from aurafarm_hub.app import create_app
from aurafarm_hub.auth.cookies import LOCAL_COOKIE, PUBLIC_COOKIE
from aurafarm_hub.config import Settings
from fastapi import Request
from fastapi.testclient import TestClient

ORIGIN = "https://farm.example"
READS = {"GET", "HEAD", "OPTIONS"}


def _client(**settings: object) -> TestClient:
    app = create_app(Settings(**settings))

    @app.api_route("/api/probe", methods=["GET", "POST"])
    def probe(request: Request) -> dict[str, object]:
        return request.state.user.model_dump()

    return TestClient(app, base_url="http://127.0.0.1:8470", client=("127.0.0.1", 50000))


def _routes(client: TestClient) -> list[tuple[str, str]]:
    """Every (method, path) of the API, taken from the schema."""
    routes = [
        (method.upper(), path)
        for path, item in client.app.openapi()["paths"].items()
        for method in item
    ]
    assert ("GET", "/api/services") in routes
    assert ("POST", "/api/cases") in routes
    assert all(path.startswith("/api/") for _, path in routes)
    return routes


def _send(client: TestClient, method: str, path: str) -> tuple[int, dict]:
    url = re.sub(r"\{[^}]+\}", "1", path)
    response = client.request(method, url, json=None if method in READS else {})
    return response.status_code, response.json()


def test_every_route_outside_the_public_list_needs_a_session(sign_in) -> None:
    client = sign_in(_client())
    client.cookies.clear()

    for method, path in _routes(client):
        if (method, path) not in PUBLIC_ROUTES:
            assert _send(client, method, path) == (401, {"detail": "sign in"}), (method, path)


def test_the_public_list_is_the_one_of_the_spec() -> None:
    assert PUBLIC_ROUTES == {
        ("GET", "/api/health"),
        ("GET", "/api/status"),
        ("GET", "/api/auth/session"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
    }


def test_a_viewer_reads_but_writes_nothing_else_than_the_own_password(sign_in) -> None:
    client = sign_in(_client(), "viewer")
    open_writes = {("POST", "/api/auth/password"), *PUBLIC_ROUTES}
    writes = [route for route in _routes(client) if route[0] not in READS]

    for route in writes:
        if route not in open_writes:
            assert _send(client, *route) == (403, {"detail": "admin only"}), route
    assert client.get("/api/services").status_code == 200
    assert client.get("/api/probe").json()["role"] == "viewer"


def test_an_admin_passes(sign_in) -> None:
    client = sign_in(_client())

    user = client.post("/api/probe", json={}).json()

    assert user == {"id": 1, "username": "test-admin", "role": "admin"}
    # The body is looked at, so the guard let it through.
    assert client.post("/api/cases", json={}).status_code == 422


def test_a_dead_session_is_no_session(sign_in) -> None:
    client = sign_in(_client())
    client.app.state.store.end_session(client.cookies[LOCAL_COOKIE])

    assert client.get("/api/services").status_code == 401


def test_the_request_checks_come_before_the_session(sign_in) -> None:
    client = sign_in(_client())
    evil = {"Origin": "http://evil.example"}

    assert client.post("/api/probe", json={}, headers=evil).status_code == 403
    assert client.post("/api/auth/login", json={}, headers=evil).status_code == 403
    client.cookies.clear()
    assert client.post("/api/probe", json={}, headers=evil).status_code == 403


def test_login_from_another_machine_needs_the_public_address(sign_in) -> None:
    client = sign_in(_client(host="0.0.0.0"))

    for path in ("/api/auth/login", "/api/auth/logout", "/api/probe"):
        assert client.post(path, json={}, headers={"Host": "hub.lan"}).status_code == 403


def test_a_public_request_reads_only_the_secure_cookie(sign_in) -> None:
    client = sign_in(_client(host="0.0.0.0", public_origin=ORIGIN))
    token = client.cookies[LOCAL_COOKIE]
    client.cookies.clear()
    public = {"Host": "farm.example", "Origin": ORIGIN, "X-Forwarded-For": "127.0.0.1"}

    def status(method: str, cookie: str, headers: dict[str, str]) -> int:
        headers = {**headers, "Cookie": f"{cookie}={token}"}
        body = None if method == "GET" else {}
        return client.request(method, "/api/probe", json=body, headers=headers).status_code

    assert status("GET", PUBLIC_COOKIE, public) == 200
    assert status("POST", PUBLIC_COOKIE, public) == 200
    assert status("POST", PUBLIC_COOKIE, {"Host": "farm.example"}) == 403
    assert status("GET", LOCAL_COOKIE, public) == 401
    assert status("GET", PUBLIC_COOKIE, {}) == 401
    assert status("GET", LOCAL_COOKIE, {}) == 200


def test_without_a_store_nothing_is_shown() -> None:
    client = _client()

    for method, path in _routes(client):
        if (method, path) not in PUBLIC_ROUTES:
            expected = (503, {"detail": "login is unavailable"})
            assert _send(client, method, path) == expected, (method, path)
    assert client.get("/api/health").status_code == 200


def test_with_login_off_everyone_is_the_local_admin() -> None:
    client = _client(auth="off")

    user = {"id": 0, "username": "local", "role": "admin"}
    assert client.get("/api/probe").json() == user
    assert client.post("/api/probe", json={}).json() == user


@pytest.mark.parametrize(
    ("settings", "status"),
    [
        ({}, 200),
        ({"auth": "off"}, 200),
        ({"host": "0.0.0.0"}, 404),
        ({"public_origin": ORIGIN}, 404),
    ],
)
def test_the_docs_routes_exist_on_this_machine_only(settings: dict, status: int) -> None:
    client = _client(**settings)

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == status, path


@pytest.mark.parametrize(("headers", "used"), [({}, True), ({"X-AuraFarm-Automatic": "1"}, False)])
@pytest.mark.parametrize("path", ["/api/services", "/api/auth/session"])
def test_an_automatic_read_is_no_use_of_the_session(
    login_client, sign_in, path: str, headers: dict[str, str], used: bool
) -> None:
    client = sign_in(login_client())
    database = client.app.state.store._connection
    before = (datetime.now(UTC) - timedelta(days=6)).isoformat(timespec="microseconds")
    database.execute("UPDATE sessions SET last_seen_at = ?", (before,))

    assert client.get(path, headers=headers).status_code == 200

    (after,) = database.execute("SELECT last_seen_at FROM sessions").fetchone()
    assert (after != before) is used


def test_the_automatic_header_lets_nobody_in(login_client) -> None:
    response = login_client().get("/api/services", headers={"X-AuraFarm-Automatic": "1"})

    assert response.status_code == 401
