"""Tests for ``/api/auth/*`` (``docs/architecture/auth-spec.md`` section 5)."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from aurafarm_hub.auth.cookies import LOCAL_COOKIE, PUBLIC_COOKIE
from aurafarm_hub.auth.passwords import hash_password
from aurafarm_hub.store import Store, User
from fastapi.testclient import TestClient

PASSWORD = "made-up password 1"
OTHER = "made-up password 2"
WRONG = {"detail": "wrong name or password"}
NOW = datetime.now(UTC)


@pytest.fixture(scope="module")
def stored() -> str:
    return hash_password(PASSWORD)


@pytest.fixture
def client(login_client, stored: str) -> TestClient:
    client = login_client()
    store: Store = client.app.state.store
    store.create_user("ada", "admin", stored, NOW)
    store.create_user("eve", "viewer", stored, NOW)
    return client


@pytest.fixture
def scrypts(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One item per scrypt run."""
    runs: list[int] = []
    real = hashlib.scrypt

    def counted(*args: object, **kwargs: object) -> bytes:
        runs.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(hashlib, "scrypt", counted)
    return runs


def _login(client: TestClient, name: str = "ada", password: str = PASSWORD, **kwargs: object):
    body = {"username": name, "password": password}
    return client.post("/api/auth/login", json=body, **kwargs)


def _user(client: TestClient, name: str) -> User:
    found = client.app.state.store.find_user(name)
    assert found is not None
    return found[0]


def _sessions(client: TestClient) -> int:
    row = client.app.state.store._connection.execute("SELECT COUNT(*) FROM sessions").fetchone()
    return row[0]


def test_sign_in_read_and_sign_out(client: TestClient) -> None:
    signed_out = {"auth": "on", "user": None, "setup_needed": False}
    assert client.get("/api/auth/session").json() == signed_out

    response = _login(client, "EVE")

    user = {"username": "eve", "role": "viewer"}
    assert (response.status_code, response.json()) == (200, {"user": user})
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith("aurafarm_session=")
    for part in ("httponly", "samesite=strict", "path=/", "max-age=2592000"):
        assert part in cookie
    assert "secure" not in cookie and "domain" not in cookie
    assert client.get("/api/auth/session").json() == {**signed_out, "user": user}
    assert client.get("/api/services").status_code == 200

    token = client.cookies[LOCAL_COOKIE]
    out = client.post("/api/auth/logout", json={})
    assert (out.status_code, out.json()) == (200, {"user": None})
    assert LOCAL_COOKIE not in client.cookies
    assert _sessions(client) == 0
    client.cookies.set(LOCAL_COOKIE, token)
    assert client.get("/api/services").status_code == 401


def test_sign_out_without_a_session_is_fine(client: TestClient) -> None:
    assert client.post("/api/auth/logout", json={}).json() == {"user": None}


def test_setup_is_needed_until_an_enabled_admin_exists(login_client, stored: str) -> None:
    client = login_client()
    store = client.app.state.store

    def needed() -> bool:
        return client.get("/api/auth/session").json()["setup_needed"]

    assert needed()
    store.create_user("eve", "viewer", stored, NOW)
    assert needed()
    store.create_user("ada", "admin", stored, NOW)
    assert not needed()


def test_every_failure_is_the_same_and_costs_one_hash(
    client: TestClient, scrypts: list[int]
) -> None:
    client.app.state.store.update_user(_user(client, "eve").id, NOW, disabled=True)

    for name, password in (
        ("ada", OTHER),
        ("ada", ""),
        ("bob", PASSWORD),
        ("eve", PASSWORD),
        ("eve", OTHER),
        ("not a name!", PASSWORD),
        ("", ""),
    ):
        scrypts.clear()
        response = _login(client, name, password)
        assert (response.status_code, response.json()) == (401, WRONG), name
        assert "set-cookie" not in response.headers
        assert len(scrypts) == 1, name
    assert _sessions(client) == 0


def test_text_that_is_not_unicode_is_422(client: TestClient) -> None:
    body = r'{"username": "\ud800", "password": "\udfff"}'
    response = client.post(
        "/api/auth/login", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422


def test_a_login_makes_a_new_token_and_drops_the_carried_session(client: TestClient) -> None:
    _login(client)
    first = client.cookies[LOCAL_COOKIE]
    assert _login(client, password=OTHER).status_code == 401
    assert client.get("/api/services").status_code == 200

    _login(client)

    assert client.cookies[LOCAL_COOKIE] != first
    assert _sessions(client) == 1


def test_a_password_change_during_the_check_wins(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    store: Store = client.app.state.store
    ada = _user(client, "ada")

    def overtaken(password: str, stored: str) -> bool:
        store.update_user(ada.id, NOW, password_hash=hash_password(OTHER))
        return True

    monkeypatch.setattr("aurafarm_hub.api.password_work.verify_password", overtaken)

    assert _login(client).status_code == 401
    assert _sessions(client) == 0


def test_the_public_cookie(login_client, stored: str) -> None:
    client = login_client(peer="192.168.1.9", host="0.0.0.0", public_origin="https://farm.example")
    client.app.state.store.create_user("ada", "admin", stored, NOW)
    headers = {
        "Host": "farm.example",
        "Origin": "https://farm.example",
        "X-Forwarded-For": "192.168.1.9",
    }

    response = _login(client, headers=headers)

    assert response.status_code == 200
    first, *rest = response.headers["set-cookie"].split("; ")
    assert first.startswith(PUBLIC_COOKIE + "=")
    assert "Secure" in rest
    read = client.get("/api/services", headers={**headers, "Cookie": first})
    assert read.status_code == 200
    out = client.post("/api/auth/logout", json={}, headers={**headers, "Cookie": first})
    assert out.headers["set-cookie"].startswith(PUBLIC_COOKIE + '=""')
    assert _sessions(client) == 0


def test_changing_the_own_password(client: TestClient) -> None:
    other_session = client.app.state.store.create_session(
        _user(client, "eve").id, client.app.state.store.find_user("eve")[1], NOW
    )
    _login(client, "eve")

    def change(current: str, new: str):
        return client.post("/api/auth/password", json={"current": current, "new": new})

    wrong = change(OTHER, OTHER)
    assert (wrong.status_code, wrong.json()) == (403, {"detail": "wrong password"})
    assert change(PASSWORD, "too short").status_code == 422
    assert client.app.state.store.session_user(other_session, NOW) is not None

    changed = change(PASSWORD, OTHER)
    assert changed.status_code == 200
    assert changed.json() == {"user": {"username": "eve", "role": "viewer"}}
    assert client.get("/api/services").status_code == 200
    assert client.app.state.store.session_user(other_session, NOW) is None
    assert _login(client, "eve").status_code == 401
    assert _login(client, "eve", OTHER).status_code == 200


def test_passwords_are_normalised(client: TestClient) -> None:
    _login(client)
    long, short = "a\u0308" * 128, "a\u0308" * 11

    assert (
        client.post("/api/auth/password", json={"current": PASSWORD, "new": short}).status_code
        == 422
    )
    user = {"username": "bob", "role": "viewer", "password": short}
    assert client.post("/api/users", json=user).status_code == 422
    assert client.post("/api/users", json={**user, "password": long}).status_code == 201
    assert _login(client, "bob", "\u00e4" * 128).status_code == 200
    assert _login(client, "bob", long).status_code == 200


def test_bad_bodies_are_422_without_echo(client: TestClient) -> None:
    for body in (
        {},
        {"username": "ada"},
        {"username": "ada", "password": "hunter2hunter2", "remember": True},
        {"username": "ada", "password": "hunter2" * 40},
        {"username": "hunter2" * 40, "password": "x"},
        {"username": "ada", "password": "x", "hunter2": 1},
        {"username": ["hunter2"], "password": {"hunter2": 1}},
    ):
        response = client.post("/api/auth/login", json=body)
        assert response.status_code == 422
        assert "hunter2" not in response.text
    unknown = client.post("/api/auth/login", json={"username": "a", "password": "x", "hunter2": 1})
    assert unknown.json()["detail"][0]["loc"] == ["body", "(unknown field)"]
    _login(client)
    response = client.post("/api/auth/password", json={"current": "hunter2", "new": "hunter2"})
    assert response.status_code == 422
    assert "hunter2" not in response.text


def test_no_answer_is_cached_or_holds_a_secret(client: TestClient) -> None:
    answers = [
        client.get("/api/auth/session"),
        _login(client, password=OTHER),
        _login(client),
        client.get("/api/auth/session"),
        client.post("/api/auth/login", json={}),
        client.post("/api/auth/login", content="x"),
        client.post("/api/auth/password", json={"current": OTHER, "new": OTHER}),
    ]
    token = client.cookies[LOCAL_COOKIE]
    answers.append(client.post("/api/auth/logout", json={}))
    answers.append(client.post("/api/auth/password", json={}))

    assert [answer.status_code for answer in answers] == [
        200,
        401,
        200,
        200,
        422,
        403,
        403,
        200,
        401,
    ]
    for answer in answers:
        assert answer.headers["cache-control"] == "no-store"
        assert token not in answer.text
        assert "scrypt" not in answer.text
    assert "cache-control" not in client.get("/api/health").headers


def test_with_login_off(login_client) -> None:
    client = login_client(auth="off")

    assert client.get("/api/auth/session").json() == {
        "auth": "off",
        "user": {"username": "local", "role": "admin"},
        "setup_needed": False,
    }
    off = (409, {"detail": "login is off"})
    for path in ("/api/auth/login", "/api/auth/password"):
        response = client.post(path, json={})
        assert (response.status_code, response.json()) == off
    assert client.post("/api/auth/logout", json={}).status_code == 200


def test_a_locked_database_is_503_and_sign_out_still_clears_the_cookie(
    client: TestClient, tmp_path: Path, stored: str, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "hub.db"
    failed = (503, {"detail": "the database did not answer, try again"})
    with closing(Store.open(path)) as store:
        store._connection.execute("PRAGMA busy_timeout = 1")
        store.create_user("ada", "admin", stored, NOW)
        client.app.state.store = store
        assert _login(client).status_code == 200
        token = client.cookies[LOCAL_COOKIE]
        with closing(sqlite3.connect(path, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            login = _login(client)
            assert (login.status_code, login.json()) == failed
            assert "set-cookie" not in login.headers
            change = client.post("/api/auth/password", json={"current": PASSWORD, "new": OTHER})
            assert (change.status_code, change.json()) == failed
            logout = client.post("/api/auth/logout", json={})
            assert (logout.status_code, logout.json()) == failed
            assert logout.headers["cache-control"] == "no-store"
            assert LOCAL_COOKIE not in client.cookies
        assert _login(client).status_code == 200
        kept = store.find_user("ada")[1]
    assert caplog.text.count("database is locked") >= 3
    assert caplog.text.count("Traceback") >= 3
    for secret in (
        PASSWORD,
        OTHER,
        token,
        stored,
        kept,
        hashlib.sha256(token.encode()).hexdigest(),
    ):
        assert secret not in caplog.text


def test_a_broken_database_shows_its_cause_in_the_log_without_secrets(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    store: Store = client.app.state.store
    store._connection.execute("DROP TABLE sessions")

    assert _login(client).status_code == 503

    assert "no such table: sessions" in caplog.text
    assert "create_session" in caplog.text
    for secret in (PASSWORD, store.find_user("ada")[1]):
        assert secret not in caplog.text


def test_without_a_store(login_client) -> None:
    client = login_client()
    client.app.state.store.close()
    client.app.state.store = None

    assert client.get("/api/auth/session").status_code == 503
    assert _login(client).json() == {"detail": "login is unavailable"}
    assert client.post("/api/auth/logout", json={}).status_code == 503
