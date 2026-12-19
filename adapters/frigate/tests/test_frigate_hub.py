"""The hub registry loads a Frigate instance and its login carries the secret file values."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from aurafarm_hub.config import Settings
from aurafarm_hub.registry import Registry

ADAPTERS_DIR = Path(__file__).resolve().parents[2]


async def test_registry_loads_frigate_and_login_uses_the_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "AURAFARM_SECRET_FRIGATE__NVR__USERNAME",
        "AURAFARM_SECRET_FRIGATE__NVR__PASSWORD",
        "AURAFARM_SECRET_USERNAME",
        "AURAFARM_SECRET_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)
    inventory = tmp_path / "inventory"
    secrets = tmp_path / "secrets"
    inventory.mkdir()
    secrets.mkdir()
    (inventory / "instances.yaml").write_text(
        "- adapter: frigate\n"
        "  instance: nvr\n"
        "  config:\n"
        "    http:\n"
        "      base_url: https://frigate.example.invalid:8971\n",
        encoding="utf-8",
    )
    (secrets / "frigate__nvr__username").write_text("file-user\n", encoding="utf-8")
    (secrets / "frigate__nvr__password").write_text("file-password-1\n", encoding="utf-8")
    registry = Registry(
        Settings(
            inventory_dir=inventory,
            adapters_dir=ADAPTERS_DIR,
            secrets_dir=secrets,
            data_dir=tmp_path / "data",
            db_path=tmp_path / "data" / "aurafarm.db",
        )
    )
    adapter = registry.instances["frigate:nvr"]
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    adapter._transport = httpx.MockTransport(handler)

    health = await adapter.health()

    login = seen[0]
    assert (login.method, login.url.path) == ("POST", "/api/login")
    assert json.loads(login.content) == {"user": "file-user", "password": "file-password-1"}
    assert "file-password-1" not in health.model_dump_json()
    await adapter.aclose()
