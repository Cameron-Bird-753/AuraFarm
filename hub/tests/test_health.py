"""Tests for the health endpoint."""

from __future__ import annotations

import re
from pathlib import Path

from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_health_returns_exact_body() -> None:
    client = TestClient(create_app(load_settings(env={})))

    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert re.fullmatch(r"[0-9a-f]{16}", body.pop("run"))
    assert body == {
        "status": "ok",
        "version": "0.1.0",
        "mode": "demo",
        "contract": 1,
    }


def test_health_reports_live_mode() -> None:
    settings = load_settings(
        env={
            "AURAFARM_MODE": "live",
            "AURAFARM_INVENTORY": str(REPO_ROOT / "inventory" / "demo"),
        }
    )
    client = TestClient(create_app(settings))

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["mode"] == "live"
