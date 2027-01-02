"""Tests for the store opened and closed by the app lifespan."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings
from aurafarm_hub.poller import Poller
from aurafarm_hub.store import Store, StoreError
from fastapi.testclient import TestClient


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data")


def test_create_app_without_startup_creates_no_file(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    app = create_app(settings)

    assert app.state.store is None
    assert not settings.data_dir.exists()
    assert not settings.db_path.exists()


def test_lifespan_opens_the_store_and_closes_it_afterwards(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings)
    opened: Store | None = None

    with TestClient(app) as client:
        opened = app.state.store
        assert opened is not None
        assert opened.closed is False
        assert opened.schema_version() == 4
        assert settings.db_path.exists()
        assert client.get("/api/health").status_code == 200

    assert app.state.store is None
    assert opened is not None
    assert opened.closed is True
    with pytest.raises(StoreError, match="closed"):
        opened.schema_version()


def test_lifespan_attaches_the_store_and_starts_the_poller(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))

    with TestClient(app):
        store = app.state.store
        assert store is not None
        assert app.state.registry._store is store
        assert app.state.poller is not None
        assert app.state.poller.running is True

    assert app.state.registry._store is None
    assert app.state.poller is None


def test_poll_seconds_zero_starts_no_poller(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path / "data", poll_seconds=0))

    with TestClient(app) as client:
        assert app.state.poller is None
        assert app.state.registry._store is app.state.store
        assert client.get("/api/health").status_code == 200

    assert app.state.registry._store is None


@pytest.mark.parametrize("broken", [None, "store", "poller"])
def test_adapters_are_closed_on_shutdown_and_after_a_failed_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: str | None
) -> None:
    def fail(*args: object) -> None:
        raise RuntimeError("start failed")

    calls: list[str] = []
    app = create_app(_settings(tmp_path))

    async def aclose() -> None:
        calls.append("aclose")

    monkeypatch.setattr(app.state.registry, "aclose", aclose, raising=False)
    if broken == "store":
        monkeypatch.setattr(Store, "open", fail)
    if broken == "poller":
        monkeypatch.setattr(Poller, "start", fail)

    if broken is None:
        with TestClient(app):
            assert calls == []
    else:
        with pytest.raises(RuntimeError, match="start failed"), TestClient(app):
            pass

    assert calls == ["aclose"]
    assert app.state.store is None
    assert app.state.poller is None
