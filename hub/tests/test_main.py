"""Tests for the ``python -m aurafarm_hub`` runner (no server is started)."""

from __future__ import annotations

import pytest
import uvicorn
from aurafarm_hub.__main__ import main
from aurafarm_hub.auth.log import log_event
from fastapi import FastAPI


def _record_run(monkeypatch: pytest.MonkeyPatch) -> list[tuple[FastAPI, str, int]]:
    calls: list[tuple[FastAPI, str, int]] = []

    def fake_run(app: FastAPI, *, host: str, port: int) -> None:
        calls.append((app, host, port))

    monkeypatch.setattr(uvicorn, "run", fake_run)
    return calls


def test_main_binds_localhost_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _record_run(monkeypatch)

    assert main(env={}) == 0

    assert len(calls) == 1
    app, host, port = calls[0]
    assert isinstance(app, FastAPI)
    assert host == "127.0.0.1"
    assert port == 8470
    assert app.state.settings.host == "127.0.0.1"


def test_the_login_log_is_shown_while_the_hub_runs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: log_event("sign-in", "ada", "::1"))

    assert main(env={}) == 0
    log_event("sign-in", "bob", "::1")

    err = capsys.readouterr().err
    assert err.endswith("aurafarm_hub.auth: sign-in user=ada from=::1\n")
    assert "bob" not in err


def test_main_refuses_non_local_host(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _record_run(monkeypatch)

    assert main(env={"AURAFARM_HOST": "0.0.0.0"}) == 2

    assert calls == []
    assert "0.0.0.0" in capsys.readouterr().err


@pytest.mark.parametrize("host", ["localhost", "::1"])
def test_main_allows_other_local_hosts(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    calls = _record_run(monkeypatch)

    assert main(env={"AURAFARM_HOST": host}) == 0

    assert [call[1] for call in calls] == [host]


def test_main_allows_non_local_host_with_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _record_run(monkeypatch)

    assert main(env={"AURAFARM_HOST": "0.0.0.0", "AURAFARM_ALLOW_REMOTE": "1"}) == 0

    assert len(calls) == 1
    _, host, port = calls[0]
    assert host == "0.0.0.0"
    assert port == 8470
