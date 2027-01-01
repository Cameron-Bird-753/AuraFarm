"""Tests for the login log (``docs/architecture/auth-spec.md`` section 5)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from aurafarm_hub.auth.cookies import LOCAL_COOKIE
from aurafarm_hub.auth.passwords import hash_password

PASSWORD = "made-up password 1"
OTHER = "made-up password 2"
TYPED_AS_NAME = "made-up-password-3"


def test_one_line_per_event_and_never_a_secret(
    login_client, caplog: pytest.LogCaptureFixture
) -> None:
    client = login_client(peer="::ffff:127.0.0.1")
    store = client.app.state.store
    store.create_user("ada", "admin", hash_password(PASSWORD), datetime.now(UTC))
    caplog.set_level("DEBUG")
    tokens: list[str] = []

    def login(name: str, password: str) -> None:
        client.post("/api/auth/login", json={"username": name, "password": password})
        tokens.append(client.cookies.get(LOCAL_COOKIE, "none yet"))

    def lines() -> list[str]:
        found = [r.getMessage() for r in caplog.records if r.name == "aurafarm_hub.auth"]
        for secret in (PASSWORD, OTHER, TYPED_AS_NAME, "scrypt", *tokens):
            assert secret not in caplog.text
        caplog.clear()
        return found

    login("ADA", OTHER)
    login(TYPED_AS_NAME, "x")
    assert lines() == [
        "failed sign-in user=ada from=127.0.0.1",
        "failed sign-in user=(unknown) from=127.0.0.1",
    ]
    login("ada", PASSWORD)
    assert lines() == ["sign-in user=ada from=127.0.0.1"]

    bob = {"username": "bob", "role": "viewer", "password": PASSWORD}
    url = f"/api/users/{client.post('/api/users', json=bob).json()['id']}"
    client.post("/api/users", json=bob)
    client.patch(url, json={"role": "admin", "password": OTHER})
    client.patch(url, json={"disabled": True})
    client.patch("/api/users/99", json={"disabled": True})
    assert lines() == [
        "user added user=bob from=127.0.0.1 by=ada role=viewer",
        "user changed user=bob from=127.0.0.1 by=ada role=admin password=new",
        "user changed user=bob from=127.0.0.1 by=ada disabled=True",
    ]
    login("bob", OTHER)
    assert lines() == ["failed sign-in user=bob from=127.0.0.1"]

    for current in (OTHER, PASSWORD):
        client.post("/api/auth/password", json={"current": current, "new": OTHER})
    client.post("/api/auth/logout", json={})
    client.post("/api/auth/logout", json={})
    assert lines() == [
        "wrong current password user=ada from=127.0.0.1",
        "password changed user=ada from=127.0.0.1",
        "sign-out user=ada from=127.0.0.1",
    ]
