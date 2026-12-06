"""Tests for manifest validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from aurafarm_sdk import CONTRACT_VERSION
from aurafarm_sdk.manifest import Capability, Manifest, ManifestError, load_manifest


def manifest_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "demo",
        "name": "Demo",
        "version": "0.1.0",
        "contract": 1,
        "entrypoint": "adapter:DemoAdapter",
        "capabilities": ["health", "discover"],
    }
    data.update(overrides)
    return data


def write_manifest(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "adapters" / "demo" / "manifest.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_valid_manifest_loads(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data())

    manifest = load_manifest(path)

    assert isinstance(manifest, Manifest)
    assert manifest.id == "demo"
    assert manifest.contract == CONTRACT_VERSION
    assert manifest.entrypoint == "adapter:DemoAdapter"
    assert manifest.capabilities == [Capability.HEALTH, Capability.DISCOVER]
    assert manifest.multi_instance is False
    assert manifest.category == []
    assert manifest.actions == []


def test_wrong_contract_names_file_and_field(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data(contract=2))

    with pytest.raises(ManifestError) as excinfo:
        load_manifest(path)

    message = str(excinfo.value)
    assert str(path) in message
    assert "contract" in message
    assert "must be 1" in message


def test_missing_health_capability_names_file_and_field(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data(capabilities=["discover"]))

    with pytest.raises(ManifestError) as excinfo:
        load_manifest(path)

    message = str(excinfo.value)
    assert str(path) in message
    assert "capabilities" in message
    assert "health" in message


def test_bad_id_names_file_and_field(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data(id="Demo!"))

    with pytest.raises(ManifestError) as excinfo:
        load_manifest(path)

    message = str(excinfo.value)
    assert str(path) in message
    assert "id" in message


def test_unknown_field_names_file_and_field(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data(unexpected_field=True))

    with pytest.raises(ManifestError) as excinfo:
        load_manifest(path)

    message = str(excinfo.value)
    assert str(path) in message
    assert "unexpected_field" in message


def test_missing_required_field_raises(tmp_path: Path) -> None:
    data = manifest_data()
    del data["name"]
    path = write_manifest(tmp_path, data)

    with pytest.raises(ManifestError, match="name"):
        load_manifest(path)


def test_unknown_capability_raises(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data(capabilities=["health", "teleport"]))

    with pytest.raises(ManifestError, match="capabilities"):
        load_manifest(path)


def test_bad_entrypoint_raises(tmp_path: Path) -> None:
    path = write_manifest(tmp_path, manifest_data(entrypoint="adapter"))

    with pytest.raises(ManifestError, match="entrypoint"):
        load_manifest(path)


def test_missing_manifest_file_raises(tmp_path: Path) -> None:
    missing = tmp_path / "adapters" / "nope" / "manifest.yaml"

    with pytest.raises(ManifestError) as excinfo:
        load_manifest(missing)

    assert str(missing) in str(excinfo.value)


def test_non_mapping_yaml_raises(tmp_path: Path) -> None:
    path = tmp_path / "manifest.yaml"
    path.write_text("- just\n- a\n- list\n", encoding="utf-8")

    with pytest.raises(ManifestError, match="mapping"):
        load_manifest(path)
