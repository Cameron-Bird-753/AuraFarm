"""Tests for ``GET /api/instances``."""

from __future__ import annotations

from pathlib import Path

from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings, load_settings
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
ROW_KEYS = {
    "key",
    "adapter",
    "adapter_name",
    "instance",
    "version",
    "category",
    "capabilities",
    "health",
}


def test_lists_every_demo_instance_with_health() -> None:
    response = TestClient(create_app(load_settings(env={"AURAFARM_AUTH": "off"}))).get(
        "/api/instances"
    )

    assert response.status_code == 200
    rows = response.json()
    assert [row["key"] for row in rows] == [
        "demo:homeassistant",
        "demo:opnsense",
        "demo:pve1",
        "demo:pve2",
        "demo:truenas",
    ]
    for row in rows:
        assert set(row) == ROW_KEYS
        assert set(row["health"]) == {"status", "reason", "checked_at"}
    assert rows[0]["health"]["status"] == "down"
    assert "metrics" in rows[0]["capabilities"]


def test_no_config_values_addresses_or_secret_names(tmp_path: Path, monkeypatch, sign_in) -> None:
    for name in ("vlans.yaml", "hosts.yaml", "services.yaml"):
        (tmp_path / name).write_text("[]\n", encoding="utf-8")
    (tmp_path / "instances.yaml").write_text(
        "- adapter: proxmox\n"
        "  instance: sample\n"
        "  config:\n"
        "    http:\n"
        "      base_url: http://127.0.0.1:1/private-path\n"
        "      allow_http: true\n",
        encoding="utf-8",
    )
    # A malformed token is read, then refused before any request is made.
    monkeypatch.setenv("AURAFARM_SECRET_PROXMOX__SAMPLE__API_TOKEN", "sentinel-token-value")
    settings = Settings(inventory_dir=tmp_path, secrets_dir=tmp_path / "none", mode="live")

    response = sign_in(TestClient(create_app(settings))).get("/api/instances")

    assert response.json()[0]["health"]["reason"] == "auth_failed"
    for leak in ("private-path", "base_url", "api_token", "allow_http", "sentinel-token-value"):
        assert leak not in response.text
