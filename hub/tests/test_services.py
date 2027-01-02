"""Tests for the services API on the demo inventory."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings, load_settings
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_INVENTORY = REPO_ROOT / "inventory" / "demo"

DEMO_SERVICE_IDS = ["dns", "docs", "firewall", "home", "media", "media-share", "storage"]
HEALTH_KEYS = {"status", "reason", "detail", "checked_at"}


def _demo_client() -> TestClient:
    return TestClient(create_app(load_settings(env={"AURAFARM_AUTH": "off"})))


def _client_with_extra_service(tmp_path: Path) -> TestClient:
    """Copy the demo inventory and add one service that has no ``entity``."""
    for name in ("vlans.yaml", "hosts.yaml", "services.yaml", "instances.yaml"):
        shutil.copy(DEMO_INVENTORY / name, tmp_path / name)
    services: list[dict[str, Any]] = yaml.safe_load(
        (tmp_path / "services.yaml").read_text(encoding="utf-8")
    )
    services.append({"id": "notes", "name": "Notes", "host": "pve1", "category": "docs"})
    (tmp_path / "services.yaml").write_text(yaml.safe_dump(services), encoding="utf-8")
    return TestClient(create_app(Settings(inventory_dir=tmp_path, auth="off")))


def test_list_services_is_sorted_with_health() -> None:
    client = _demo_client()

    response = client.get("/api/services")

    assert response.status_code == 200
    services = response.json()
    assert [service["id"] for service in services] == DEMO_SERVICE_IDS
    for service in services:
        assert set(service) == {
            "id",
            "name",
            "host",
            "category",
            "url",
            "ports",
            "entity",
            "health",
        }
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


# --- history --------------------------------------------------------------


def _history_settings(tmp_path: Path, inventory_dir: Path = DEMO_INVENTORY) -> Settings:
    return Settings(
        inventory_dir=inventory_dir,
        data_dir=tmp_path / "data",
        poll_seconds=0,
        auth="off",
    )


def test_history_returns_events_newest_first_and_honours_limit(tmp_path: Path) -> None:
    app = create_app(_history_settings(tmp_path))
    base = datetime(2026, 1, 1, tzinfo=UTC)

    with TestClient(app) as client:
        store = app.state.store
        assert store is not None
        store.record_health("demo:pve2", Health(status=HealthStatus.UP, checked_at=base))
        store.record_health(
            "demo:pve2",
            Health(
                status=HealthStatus.DOWN,
                reason=ErrorCode.UNREACHABLE,
                detail="connection refused",
                checked_at=base + timedelta(seconds=1),
            ),
        )

        response = client.get("/api/services/media/history")

        assert response.status_code == 200
        body = response.json()
        assert body["service"] == "media"
        assert body["instance"] == "demo:pve2"
        assert [event["status"] for event in body["events"]] == ["down", "up"]
        assert set(body["events"][0]) == {"status", "reason", "detail", "checked_at"}
        assert body["events"][0]["reason"] == "unreachable"
        assert body["events"][0]["detail"] == "connection refused"

        limited = client.get("/api/services/media/history", params={"limit": 1}).json()
        assert [event["status"] for event in limited["events"]] == ["down"]


def test_history_limit_outside_the_range_is_422(tmp_path: Path) -> None:
    app = create_app(_history_settings(tmp_path))

    with TestClient(app) as client:
        for limit in (0, 501):
            response = client.get("/api/services/media/history", params={"limit": limit})
            assert response.status_code == 422


def test_history_unknown_service_returns_exact_404_body(tmp_path: Path) -> None:
    app = create_app(_history_settings(tmp_path))

    with TestClient(app) as client:
        response = client.get("/api/services/ghost/history")

        assert response.status_code == 404
        assert response.json() == {"detail": "unknown service"}


def test_history_for_service_without_entity_is_empty(tmp_path: Path) -> None:
    inventory_dir = tmp_path / "inventory"
    inventory_dir.mkdir()
    for name in ("vlans.yaml", "hosts.yaml", "services.yaml", "instances.yaml"):
        shutil.copy(DEMO_INVENTORY / name, inventory_dir / name)
    services: list[dict[str, Any]] = yaml.safe_load(
        (inventory_dir / "services.yaml").read_text(encoding="utf-8")
    )
    services.append({"id": "notes", "name": "Notes", "host": "pve1", "category": "docs"})
    (inventory_dir / "services.yaml").write_text(yaml.safe_dump(services), encoding="utf-8")
    app = create_app(_history_settings(tmp_path, inventory_dir))

    with TestClient(app) as client:
        response = client.get("/api/services/notes/history")

        assert response.status_code == 200
        assert response.json() == {"service": "notes", "instance": None, "events": []}


def test_history_without_open_store_is_503(tmp_path: Path) -> None:
    app = create_app(_history_settings(tmp_path))
    client = TestClient(app)

    response = client.get("/api/services/media/history")

    assert response.status_code == 503
    assert response.json() == {"detail": "store not open"}
