"""mocklab app: fixtures are served, faults work, login sets the cookie."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from aurafarm_mocklab.app import create_app
from fastapi.testclient import TestClient

ADAPTERS = Path(__file__).resolve().parents[2] / "adapters"
SAMPLE_DIRS = sorted(ADAPTERS.glob("*/fixtures/http/sample"))
FIXTURES = [
    pytest.param(path, id=f"{path.parents[3].name}/{path.name}")
    for folder in SAMPLE_DIRS
    for path in sorted(folder.glob("*.json"))
]


def test_every_adapter_has_a_sample_folder() -> None:
    assert {folder.parents[2].name for folder in SAMPLE_DIRS} >= {
        "proxmox",
        "homeassistant",
        "frigate",
    }


@pytest.mark.parametrize("fixture", FIXTURES)
def test_every_sample_fixture_is_served(fixture: Path) -> None:
    data = json.loads(fixture.read_text(encoding="utf-8"))
    client = TestClient(create_app(fixture.parent), follow_redirects=False)
    response = client.request(data["method"], data["path"], params=data.get("query") or None)
    assert response.status_code == data["status"]
    assert response.json() == data["body"]


def test_ha_root_with_trailing_slash_is_not_redirected() -> None:
    client = TestClient(
        create_app(ADAPTERS / "homeassistant" / "fixtures" / "http" / "sample"),
        follow_redirects=False,
    )
    response = client.get("/api/")
    assert response.status_code == 200
    assert response.json() == {"message": "API running."}


def test_unmatched_request_is_404() -> None:
    client = TestClient(create_app(ADAPTERS / "proxmox" / "fixtures" / "http" / "sample"))
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.json() == {"error": "no fixture"}
    # right path, wrong method
    assert client.post("/api2/json/version").status_code == 404
    # right path, wrong query
    assert client.get("/api2/json/version", params={"x": "1"}).status_code == 404


def _client(slow_seconds: float = 0.01) -> TestClient:
    folder = ADAPTERS / "proxmox" / "fixtures" / "http" / "sample"
    return TestClient(create_app(folder, slow_seconds=slow_seconds))


def test_fault_defaults_to_ok() -> None:
    client = _client()
    assert client.get("/_mocklab/fault").json() == {"mode": "ok"}
    assert client.get("/api2/json/version").status_code == 200


@pytest.mark.parametrize(("mode", "status"), [("down", 503), ("error", 500), ("auth", 401)])
def test_fault_modes_change_the_status(mode: str, status: int) -> None:
    client = _client()
    assert client.put("/_mocklab/fault", json={"mode": mode}).json() == {"mode": mode}
    assert client.get("/_mocklab/fault").json() == {"mode": mode}
    assert client.get("/api2/json/version").status_code == status
    # the control route keeps answering
    assert client.put("/_mocklab/fault", json={"mode": "ok"}).status_code == 200
    assert client.get("/api2/json/version").status_code == 200


def test_slow_mode_sleeps_then_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr("aurafarm_mocklab.app.asyncio.sleep", fake_sleep)
    client = _client(slow_seconds=2.5)
    client.put("/_mocklab/fault", json={"mode": "slow"})
    assert client.get("/api2/json/version").status_code == 200
    assert slept == [2.5]


def test_unknown_fault_mode_is_rejected() -> None:
    client = _client()
    assert client.put("/_mocklab/fault", json={"mode": "melt"}).status_code == 422
    assert client.get("/_mocklab/fault").json() == {"mode": "ok"}


def test_faults_are_per_app() -> None:
    first, second = _client(), _client()
    first.put("/_mocklab/fault", json={"mode": "down"})
    assert second.get("/api2/json/version").status_code == 200


def test_login_sets_the_frigate_cookie() -> None:
    client = TestClient(create_app(ADAPTERS / "frigate" / "fixtures" / "http" / "sample"))
    response = client.post("/api/login", json={"user": "u", "password": "p"})
    assert response.status_code == 200
    assert response.cookies.get("frigate_token") == "mocklab"


def test_missing_fixture_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_app(tmp_path / "missing")


def test_head_falls_back_to_the_get_fixture() -> None:
    assert _client().head("/api2/json/version").status_code == 200


def test_times_move_with_the_clock_of_the_fixture(tmp_path: Path) -> None:
    fixture = {
        "method": "GET",
        "path": "/x",
        "query": {},
        "status": 200,
        "clock": 1000,
        "body": {"data": [{"starttime": 900, "vmid": 900}]},
    }
    (tmp_path / "x.json").write_text(json.dumps(fixture), encoding="utf-8")

    def served(now: float | None) -> object:
        return TestClient(create_app(tmp_path, now=now)).get("/x").json()["data"]

    assert served(5000.7) == [{"starttime": 4900, "vmid": 900}]
    assert served(None) == [{"starttime": 900, "vmid": 900}]
