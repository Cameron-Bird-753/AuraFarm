"""Tests for the health endpoint."""

from __future__ import annotations

from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from fastapi.testclient import TestClient


def test_health_returns_exact_body() -> None:
    client = TestClient(create_app(load_settings(env={})))

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": "0.1.0",
        "mode": "demo",
        "contract": 1,
    }
