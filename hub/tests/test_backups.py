"""Tests for ``GET /api/backups``, ``GET /api/changes`` and the cache behind them."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from aurafarm_hub.activity import MAX_AGE
from aurafarm_hub.api.backups import backup_state
from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from aurafarm_sdk.activity import Activity, BackupRun, Change, Gap, GuestBackups
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.models import ErrorCode
from fastapi.testclient import TestClient

OFF = {"AURAFARM_POLL_SECONDS": "0", "AURAFARM_AUTH": "off"}
NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)
WEEK = timedelta(days=7)


def _run(days: float, ok: bool = True) -> BackupRun:
    return BackupRun(started_at=NOW - timedelta(days=days), ok=ok, reason=None if ok else "full")


def _guest(**fields: object) -> GuestBackups:
    return GuestBackups(
        **{"entity_id": "demo:pve1:vm/101", "name": "web", "kind": "vm", "node": "pve1", **fields}
    )


LONG_AGO = NOW - timedelta(days=60)


@pytest.mark.parametrize(
    ("fields", "state"),
    [
        ({"last_good": _run(1)}, "fine"),
        ({"last_good": _run(7), "complete": True}, "fine"),
        ({"last_good": _run(7.1), "complete": True}, "old"),
        ({"last_good": _run(8), "complete": False}, "unknown"),
        ({"last_good": _run(2), "last_failed": _run(1, ok=False)}, "failed"),
        ({"last_good": _run(1), "last_failed": _run(2, ok=False)}, "fine"),
        ({"last_failed": _run(2, ok=False)}, "failed"),
        ({"last_good": _run(-1), "complete": True}, "unknown"),
        ({"last_good": _run(1), "last_failed": _run(-1, ok=False)}, "unknown"),
        ({"last_good": _run(-0.001)}, "fine"),
        ({"complete": True, "history_from": LONG_AGO}, "never"),
        ({"complete": False, "history_from": LONG_AGO}, "unknown"),
        ({"complete": True, "history_from": NOW - timedelta(days=3)}, "unknown"),
        ({"complete": True}, "unknown"),
        ({"complete": True, "files_listed": True}, "never"),
    ],
)
def test_backup_state(fields: dict[str, object], state: str) -> None:
    assert backup_state(_guest(**fields), NOW, WEEK) == state


class _Adapter:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls = 0

    async def activity(self) -> Activity:
        self.calls += 1
        await asyncio.sleep(0)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result  # type: ignore[return-value]


def _app(**adapters: object):
    app = create_app(load_settings(env=OFF))
    for name, result in adapters.items():
        app.state.registry._adapters[f"demo:{name}"] = _Adapter(result)
    return app


def test_demo_lab_shows_every_state_but_unknown(tmp_path: Path) -> None:
    client = TestClient(create_app(load_settings(env=OFF)))

    body = client.get("/api/backups").json()

    guests = {guest["name"]: guest for guest in body["guests"]}
    assert {name: guest["state"] for name, guest in guests.items()} == {
        "dns-1": "fine",
        "media-1": "old",
        "docs-1": "failed",
        "media-2": "never",
    }
    assert guests["docs-1"]["services"] == [{"id": "docs", "name": "Docs"}]
    assert guests["docs-1"]["last_failed"]["reason"].endswith("No space left on device")
    assert body["max_age_days"] == 8
    assert body["errors"] == []

    changes = client.get("/api/changes").json()
    times = [change["started_at"] for change in changes["changes"]]
    assert times == sorted(times, reverse=True)
    assert changes["total"] == len(times)


def test_the_age_limit_is_a_setting() -> None:
    env = {**OFF, "AURAFARM_BACKUP_MAX_AGE_DAYS": "365"}
    body = TestClient(create_app(load_settings(env=env))).get("/api/backups").json()

    assert "old" not in {guest["state"] for guest in body["guests"]}
    with pytest.raises(ValueError):
        load_settings(env={**OFF, "AURAFARM_BACKUP_MAX_AGE_DAYS": "0"})


def test_failures_and_gaps_are_named_and_hold_no_message() -> None:
    gap = Gap(area="tasks", where="pve2", reason="not_allowed")
    app = _app(
        pve1=AdapterHttpError(ErrorCode.AUTH_FAILED, "hunter2"),
        pve2=Activity(guests=[_guest()], gaps=[gap]),
    )

    response = TestClient(app).get("/api/backups")

    body = response.json()
    assert body["errors"] == [{"instance": "demo:pve1", "reason": "auth_failed"}]
    assert body["gaps"] == [{"instance": "demo:pve2", **gap.model_dump()}]
    assert body["guests"][0]["state"] == "unknown"
    assert "hunter2" not in response.text


def test_a_job_that_named_no_guest_is_reported_until_a_newer_one_works() -> None:
    def job(hours: int, result: str) -> Change:
        start = NOW - timedelta(hours=hours)
        return Change(
            id=str(hours),
            kind="backup",
            task="vzdump",
            node="pve1",
            started_at=start,
            ended_at=start,
            result=result,
            detail="storage 'nas' is not online https://u:hunter2@nas.example/",
        )

    def failures(*jobs: Change) -> list[dict[str, str]]:
        app = _app(pve1=Activity(changes=list(jobs)), pve2=Activity())
        response = TestClient(app).get("/api/backups")
        assert "hunter2" not in response.text
        return response.json()["job_failures"]

    assert len(failures(job(2, "failed"), job(26, "ok"))) == 1
    assert failures(job(2, "ok"), job(26, "failed")) == []


async def test_open_tabs_share_one_reading(monkeypatch) -> None:
    app = _app(pve1=Activity(), pve2=RuntimeError("down"))
    now = [100.0]
    monkeypatch.setattr("aurafarm_hub.activity.monotonic", lambda: now[0])
    adapters = [app.state.registry._adapters[key] for key in ("demo:pve1", "demo:pve2")]

    await asyncio.gather(*(app.state.activity.read_all() for _ in range(5)))
    answers = await app.state.activity.read_all()
    assert [adapter.calls for adapter in adapters] == [1, 1]
    assert answers["demo:pve2"] is ErrorCode.UNREACHABLE

    now[0] += MAX_AGE
    await app.state.activity.read_all()
    assert [adapter.calls for adapter in adapters] == [2, 2]


def test_a_viewer_reads_both(sign_in) -> None:
    client = TestClient(create_app(load_settings(env={"AURAFARM_POLL_SECONDS": "0"})))
    sign_in(client, role="viewer")

    assert client.get("/api/backups").status_code == 200
    assert client.get("/api/changes").status_code == 200
