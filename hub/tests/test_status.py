"""Tests for ``GET /api/status``: what somebody without login can learn, and nothing more."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_hub.inventory import InventoryError, load_inventory
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus
from fastapi.testclient import TestClient

DEMO = Path(__file__).resolve().parents[2] / "inventory" / "demo"


class _Adapter:
    """Stand-in whose health carries everything that must stay private."""

    def __init__(self, status: HealthStatus) -> None:
        self.status = status
        self.calls = 0

    async def health(self) -> Health:
        self.calls += 1
        return Health(
            status=self.status,
            reason=None if self.status is HealthStatus.UP else ErrorCode.AUTH_FAILED,
            detail="HTTP 401 from 10.10.10.11 version 8.2.4",
            checked_at=datetime.now(UTC),
        )


def _inventory(tmp_path: Path, status: str | None) -> Path:
    folder = tmp_path / "inventory"
    shutil.copytree(DEMO, folder)
    (folder / "status.yaml").unlink()
    if status is not None:
        (folder / "status.yaml").write_text(status, encoding="utf-8")
    return folder


def _client(tmp_path: Path, status: str | None) -> TestClient:
    """A hub with login on, and nobody signed in."""
    app = create_app(Settings(inventory_dir=_inventory(tmp_path, status), mode="live"))
    return TestClient(app, base_url="http://127.0.0.1:8470")


@pytest.mark.parametrize("status", [None, "", "[]"])
def test_off_by_default(tmp_path: Path, status: str | None) -> None:
    client = _client(tmp_path, status)

    response = client.get("/api/status")

    assert response.status_code == 200
    assert response.json() == {"services": []}


def test_only_the_chosen_names_and_up_or_down_leave_the_hub(tmp_path: Path, sign_in) -> None:
    client = _client(
        tmp_path,
        "- {service: storage, name: Files}\n"
        "- {service: dns, name: Name lookups}\n"
        "- {service: media, name: Films}\n",
    )
    adapters = client.app.state.registry._adapters
    adapters["demo:truenas"] = _Adapter(HealthStatus.DOWN)
    adapters["demo:pve1"] = _Adapter(HealthStatus.UP)
    adapters["demo:pve2"] = _Adapter(HealthStatus.DEGRADED)

    response = client.get("/api/status")

    # The whole answer, so that a new field fails here. A problem that is not an outage is "up".
    assert json.loads(response.text) == {
        "services": [
            {"name": "Files", "status": "down"},
            {"name": "Name lookups", "status": "up"},
            {"name": "Films", "status": "up"},
        ]
    }
    headers = " ".join(f"{name}: {value}" for name, value in response.headers.items())
    for private in ("10.10.10", "8.2.4", "401", "truenas", "pve", "demo:", "storage", "auth"):
        assert private not in response.text + headers, private
    # A sign-in does not add anything to it.
    assert sign_in(client).get("/api/status").json() == response.json()


def test_choosing_services_opens_nothing_else(tmp_path: Path, sign_in) -> None:
    client = _client(tmp_path, "- {service: dns, name: Name lookups}\n")
    sign_in(client)
    client.cookies.clear()

    for path in (
        "services",
        "services/dns",
        "services/dns/history",
        "topology",
        "discovery",
        "instances",
        "resources",
        "cases",
        "users",
        "status/dns",
        "status/",
    ):
        response = client.get(f"/api/{path}", follow_redirects=False)
        assert response.status_code in {401, 404, 307}, path
        assert "Name lookups" not in response.text
    assert client.post("/api/status", json={}).status_code == 405


def test_a_service_without_a_health_source_is_unknown_not_up(tmp_path: Path) -> None:
    client = _client(tmp_path, "- {service: dns, name: Name lookups}\n")
    service = client.app.state.inventory.service("dns")
    service.entity = None

    assert client.get("/api/status").json()["services"] == [
        {"name": "Name lookups", "status": "unknown"}
    ]


def test_visitors_share_one_question_to_the_service(tmp_path: Path) -> None:
    client = _client(tmp_path, "- {service: dns, name: Name lookups}\n")
    adapter = client.app.state.registry._adapters["demo:pve1"] = _Adapter(HealthStatus.UP)

    for _ in range(20):
        client.get("/api/status")

    assert adapter.calls == 1


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ("- {service: nope, name: X}", "unknown service 'nope'"),
        ("- {service: dns, name: X}\n- {service: dns, name: Y}", "'dns' is listed twice"),
        ("- {service: dns}", "name"),
        ("- {service: dns, name: ''}", "name"),
        ('- {service: dns, name: "a\\nb"}', "one line"),
        ("- {service: dns, name: X, url: http://x}", "url"),
        ("services: [dns]", "expected a top-level list"),
    ],
)
def test_a_mistake_in_the_file_stops_the_start(tmp_path: Path, status: str, message: str) -> None:
    with pytest.raises(InventoryError, match="status.yaml") as caught:
        load_inventory(_inventory(tmp_path, status))

    assert message in str(caught.value)


def test_live_mode_does_not_publish_the_demo_folder(caplog: pytest.LogCaptureFixture) -> None:
    app = create_app(Settings(inventory_dir=DEMO, mode="live"))

    body = TestClient(app, base_url="http://127.0.0.1:8470").get("/api/status").json()

    assert body == {"services": []}
    assert [record.getMessage() for record in caplog.records] == [
        "live mode uses the demo inventory: its status.yaml is ignored, "
        "so the public status page shows nothing"
    ]
