"""Tests for the services API on the demo inventory."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings, load_settings
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_INVENTORY = REPO_ROOT / "inventory" / "demo"

DEMO_SERVICE_IDS = ["dns", "docs", "firewall", "home", "media", "media-share", "storage"]
HEALTH_KEYS = {"status", "reason", "detail", "checked_at"}


def _demo_client() -> TestClient:
    return TestClient(create_app(load_settings(env={})))


def _client_with_extra_service(tmp_path: Path) -> TestClient:
    """Copy the demo inventory and add one service that has no ``entity``."""
    for name in ("vlans.yaml", "hosts.yaml", "services.yaml", "instances.yaml"):
        shutil.copy(DEMO_INVENTORY / name, tmp_path / name)
    services: list[dict[str, Any]] = yaml.safe_load(
        (tmp_path / "services.yaml").read_text(encoding="utf-8")
    )
    services.append({"id": "notes", "name": "Notes", "host": "pve1", "category": "docs"})
    (tmp_path / "services.yaml").write_text(yaml.safe_dump(services), encoding="utf-8")
    return TestClient(create_app(Settings(inventory_dir=tmp_path)))


def test_list_services_is_sorted_with_health() -> None:
    client = _demo_client()

    response = client.get("/api/services")

    assert response.status_code == 200
    services = response.json()
    assert [service["id"] for service in services] == DEMO_SERVICE_IDS
    for service in services:
        assert set(service) == {"id", "name", "host", "category", "url", "entity", "health"}
        assert set(service["health"]) == HEALTH_KEYS


def test_truenas_service_shows_degraded() -> None:
    client = _demo_client()

    services = {service["id"]: service for service in client.get("/api/services").json()}

    assert services["media-share"]["health"]["status"] == "degraded"
    assert services["media-share"]["health"]["reason"] == "degraded"


def test_service_without_entity_has_null_health(tmp_path: Path) -> None:
    client = _client_with_extra_service(tmp_path)

    services = {service["id"]: service for service in client.get("/api/services").json()}

    assert services["notes"]["health"] is None
    assert len(services) == len(DEMO_SERVICE_IDS) + 1


def test_service_detail_lists_dependencies_in_order() -> None:
    client = _demo_client()

    response = client.get("/api/services/media")

    assert response.status_code == 200
    service = response.json()
    assert [item["id"] for item in service["dependencies"]] == [
        "media-share",
        "storage",
        "dns",
    ]
    assert set(service["dependencies"][0]) == {"id", "name", "health_status"}
    assert service["dependencies"][0]["health_status"] == "degraded"
    assert service["dependencies"][2]["health_status"] == "up"


def test_unknown_service_returns_exact_404_body() -> None:
    client = _demo_client()

    response = client.get("/api/services/ghost")

    assert response.status_code == 404
    assert response.json() == {"detail": "unknown service"}
