"""Signing in for tests that are not about login."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

import httpx
import pytest
from aurafarm_hub.auth.cookies import LOCAL_COOKIE
from aurafarm_hub.auth.passwords import DUMMY_HASH
from aurafarm_hub.store import Store
from fastapi import FastAPI
from fastapi.testclient import TestClient

SignIn = Callable[..., TestClient]


@pytest.fixture
def sign_in() -> Iterator[SignIn]:
    """Return ``sign_in(client, role="admin")``: the client with a session in a memory store.

    The store goes straight on ``app.state``. The lifespan is not entered, because it
    would open the configured database. No password matches the user's hash.
    """
    stores: list[Store] = []

    def sign_in(
        client: TestClient | httpx.AsyncClient, role: str = "admin", app: FastAPI | None = None
    ) -> TestClient | httpx.AsyncClient:
        state = (client.app if app is None else app).state
        if state.store is None:
            state.store = Store.open(":memory:")
            stores.append(state.store)
        now = datetime.now(UTC)
        user = state.store.create_user(f"test-{role}", role, DUMMY_HASH, now)
        token = state.store.create_session(user.id, DUMMY_HASH, now)
        assert token is not None
        client.cookies.set(LOCAL_COOKIE, token)
        return client

    yield sign_in
    for store in stores:
        store.close()
