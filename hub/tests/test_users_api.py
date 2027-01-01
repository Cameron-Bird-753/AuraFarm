"""Tests for ``/api/users`` (``docs/architecture/auth-spec.md`` section 5)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from aurafarm_hub.auth.passwords import DUMMY_HASH, verify_password
from aurafarm_hub.auth.throttle import HashSlots
from fastapi.testclient import TestClient

PASSWORD = "made-up password 1"
NEW = {"username": "Bob", "role": "viewer", "password": PASSWORD}
KEYS = {"id", "username", "role", "disabled", "created_at"}


@pytest.fixture
def admin(login_client, sign_in) -> TestClient:
    return sign_in(login_client())


def _session_of(client: TestClient, name: str) -> str:
    store = client.app.state.store
    user, stored = store.find_user(name)
    token = store.create_session(user.id, stored, datetime.now(UTC))
    assert token is not None
    return token


def _alive(client: TestClient, token: str) -> bool:
    return client.app.state.store.session_user(token, datetime.now(UTC)) is not None


def test_add_and_list(admin: TestClient) -> None:
    response = admin.post("/api/users", json=NEW)

    assert response.status_code == 201
    row = response.json()
    assert set(row) == KEYS
    assert (row["username"], row["role"], row["disabled"]) == ("bob", "viewer", False)
    assert datetime.fromisoformat(row["created_at"]).tzinfo is not None
    rows = admin.get("/api/users").json()
    assert [item["username"] for item in rows] == ["bob", "test-admin"]
    assert rows[0] == row
    login = admin.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
    assert login.status_code == 200


def test_a_taken_name(admin: TestClient) -> None:
    admin.post("/api/users", json=NEW)

    response = admin.post("/api/users", json={**NEW, "username": "BOB"})

    assert (response.status_code, response.json()) == (409, {"detail": "that name is taken"})


@pytest.mark.parametrize(
    "change",
    [
        {"username": "b"},
        {"username": "bob hunter2"},
        {"role": "owner"},
        {"password": "hunter2"},
        {"password": "hunter2" * 20},
        {"disabled": False},
        {"id": 7},
    ],
)
def test_a_bad_new_user_is_422_without_echo(admin: TestClient, change: dict) -> None:
    response = admin.post("/api/users", json={**NEW, **change})

    assert response.status_code == 422
    assert "hunter2" not in response.text
    assert len(admin.get("/api/users").json()) == 1


def test_change_role_state_and_password(admin: TestClient) -> None:
    url = f"/api/users/{admin.post('/api/users', json=NEW).json()['id']}"
    for change in ({"role": "admin"}, {"disabled": True}, {"disabled": False}):
        token = None if change == {"disabled": False} else _session_of(admin, "bob")

        response = admin.patch(url, json=change)

        assert response.status_code == 200
        assert set(response.json()) == KEYS
        assert change.items() <= response.json().items()
        assert token is None or not _alive(admin, token)

    token = _session_of(admin, "bob")
    assert admin.patch(url, json={}).json()["role"] == "admin"
    assert _alive(admin, token)
    assert admin.patch(url, json={"password": PASSWORD + "!"}).status_code == 200
    assert not _alive(admin, token)
    assert verify_password(PASSWORD + "!", admin.app.state.store.find_user("bob")[1])


@pytest.mark.parametrize(
    "change",
    [
        {"role": None},
        {"disabled": None},
        {"password": None},
        {"disabled": "yes"},
        {"disabled": 1},
        {"role": "owner"},
        {"password": "hunter2"},
        {"username": "hunter2"},
    ],
)
def test_a_bad_change_is_422(admin: TestClient, change: dict) -> None:
    response = admin.patch("/api/users/1", json=change)

    assert response.status_code == 422
    assert "hunter2" not in response.text


def test_an_unknown_user(admin: TestClient) -> None:
    response = admin.patch("/api/users/99", json={"role": "viewer"})

    assert (response.status_code, response.json()) == (404, {"detail": "unknown user"})
    assert admin.patch("/api/users/0", json={}).status_code == 422
    assert admin.patch(f"/api/users/{2**63}", json={}).status_code == 422


def test_the_last_admin_stays(admin: TestClient) -> None:
    last = (409, {"detail": "the last admin must stay"})
    for change in ({"role": "viewer"}, {"disabled": True}):
        response = admin.patch("/api/users/1", json=change)
        assert (response.status_code, response.json()) == last
    assert admin.get("/api/users").status_code == 200

    admin.post("/api/users", json={**NEW, "role": "admin"})
    assert admin.patch("/api/users/1", json={"role": "viewer"}).status_code == 200
    # One's own role change ends the session.
    assert admin.get("/api/users").status_code == 401


def test_an_admin_who_sets_the_own_password_stays_signed_in(admin: TestClient) -> None:
    other = _session_of(admin, "test-admin")

    assert admin.patch("/api/users/1", json={"password": PASSWORD}).status_code == 200

    assert admin.get("/api/users").status_code == 200
    assert not _alive(admin, other)


def test_a_viewer_is_refused(login_client, sign_in) -> None:
    viewer = sign_in(login_client(), "viewer")
    refused = (403, {"detail": "admin only"})

    for method, path, body in (
        ("GET", "/api/users", None),
        ("POST", "/api/users", NEW),
        ("PATCH", "/api/users/1", {"role": "admin"}),
    ):
        response = viewer.request(method, path, json=body)
        assert (response.status_code, response.json()) == refused


def test_no_answer_has_a_secret_or_is_cached(admin: TestClient) -> None:
    answers = [
        admin.get("/api/users"),
        admin.post("/api/users", json=NEW),
        admin.patch("/api/users/1", json={"password": PASSWORD}),
        admin.patch("/api/users/99", json={}),
    ]
    for answer in answers:
        assert answer.headers["cache-control"] == "no-store"
        assert PASSWORD not in answer.text
        assert "scrypt" not in answer.text
    assert DUMMY_HASH not in answers[0].text


def test_a_busy_hub_hashes_nothing(admin: TestClient) -> None:
    slots = HashSlots(2, wait=0.01)
    admin.app.state.hash_slots = admin.app.state.throttle.known_slots = slots
    with slots.take(), slots.take():
        assert admin.post("/api/users", json=NEW).status_code == 429
        assert admin.patch("/api/users/1", json={"password": PASSWORD}).status_code == 429
        assert admin.patch("/api/users/1", json={"disabled": False}).status_code == 200


def test_a_full_lane_for_known_clients_leaves_the_normal_one(admin: TestClient) -> None:
    known = admin.app.state.throttle.known_slots = HashSlots(1, wait=0.01)
    normal = admin.app.state.hash_slots = HashSlots(1, wait=0.01)
    with known.take():
        assert admin.post("/api/users", json=NEW).status_code == 201
        login = {"username": NEW["username"], "password": NEW["password"]}
        assert admin.post("/api/auth/login", json=login).status_code == 200
        with normal.take():
            assert admin.post("/api/auth/login", json=login).status_code == 429


def test_with_login_off(login_client) -> None:
    client = login_client(auth="off")

    for method, path in (("GET", "/api/users"), ("POST", "/api/users"), ("PATCH", "/api/users/1")):
        response = client.request(method, path, json=None if method == "GET" else {})
        assert (response.status_code, response.json()) == (409, {"detail": "login is off"})
