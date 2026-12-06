"""Tests for hub settings."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurafarm_hub.config import Settings, load_settings


@pytest.fixture
def repo_root() -> Path:
    # hub/tests/test_config.py -> parents[2] is the repository root
    return Path(__file__).resolve().parents[2]


def test_defaults(repo_root: Path) -> None:
    settings = load_settings(env={})

    assert settings.host == "127.0.0.1"
    assert settings.port == 8470
    assert settings.mode == "demo"
    assert settings.repo_root == repo_root
    assert settings.inventory_dir == repo_root / "inventory" / "demo"
    assert settings.adapters_dir == repo_root / "adapters"
    assert settings.data_dir == repo_root / "data"
    assert settings.secrets_dir == repo_root / "data" / "secrets"


def test_settings_direct_construction_uses_defaults(repo_root: Path) -> None:
    settings = Settings()

    assert settings.repo_root == repo_root
    assert settings.inventory_dir == repo_root / "inventory" / "demo"
    assert settings.secrets_dir == repo_root / "data" / "secrets"


def test_host_override() -> None:
    settings = load_settings(env={"AURAFARM_HOST": "localhost"})

    assert settings.host == "localhost"
    assert settings.port == 8470


def test_port_override() -> None:
    settings = load_settings(env={"AURAFARM_PORT": "9000"})

    assert settings.port == 9000
    assert isinstance(settings.port, int)


def test_mode_override_demo() -> None:
    settings = load_settings(env={"AURAFARM_MODE": "demo"})

    assert settings.mode == "demo"


def test_repo_root_override_derives_directories(tmp_path: Path) -> None:
    settings = load_settings(env={"AURAFARM_ROOT": str(tmp_path)})

    assert settings.repo_root == tmp_path
    assert settings.inventory_dir == tmp_path / "inventory" / "demo"
    assert settings.adapters_dir == tmp_path / "adapters"
    assert settings.data_dir == tmp_path / "data"
    assert settings.secrets_dir == tmp_path / "data" / "secrets"


def test_inventory_dir_override(tmp_path: Path) -> None:
    settings = load_settings(env={"AURAFARM_INVENTORY": str(tmp_path / "inv")})

    assert settings.inventory_dir == tmp_path / "inv"


def test_adapters_dir_override(tmp_path: Path) -> None:
    settings = load_settings(env={"AURAFARM_ADAPTERS": str(tmp_path / "adapters-x")})

    assert settings.adapters_dir == tmp_path / "adapters-x"


def test_data_dir_override(tmp_path: Path) -> None:
    target = tmp_path / "data-x"
    settings = load_settings(env={"AURAFARM_DATA": str(target)})

    assert settings.data_dir == target
    assert settings.secrets_dir == target / "secrets"


def test_secrets_dir_override(tmp_path: Path) -> None:
    target = tmp_path / "secrets-x"
    settings = load_settings(env={"AURAFARM_SECRETS": str(target)})

    assert settings.secrets_dir == target


def test_bad_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="mode must be 'demo'"):
        load_settings(env={"AURAFARM_MODE": "production"})


@pytest.mark.parametrize("port", ["0", "65536", "-1", "not-a-number"])
def test_bad_port_is_rejected(port: str) -> None:
    with pytest.raises(ValueError):
        load_settings(env={"AURAFARM_PORT": port})


def test_load_settings_does_not_create_data_dir(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    secrets_dir = data_dir / "secrets"
    assert not data_dir.exists()

    settings = load_settings(env={"AURAFARM_ROOT": str(tmp_path), "AURAFARM_DATA": str(data_dir)})

    assert settings.data_dir == data_dir
    assert settings.secrets_dir == secrets_dir
    assert not data_dir.exists()
    assert not secrets_dir.exists()
