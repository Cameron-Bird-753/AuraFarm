"""Tests for loading an adapter class from its folder."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from aurafarm_sdk.loader import load_adapter
from aurafarm_sdk.manifest import ManifestError

ADAPTER_SOURCE = """
class DemoAdapter:
    adapter_id = "demo"

    def __init__(self, instance, config, secrets):
        self.instance = instance
        self.config = config
        self.secrets = secrets

    async def health(self):
        return None
"""


def manifest_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "demo",
        "name": "Demo",
        "version": "0.1.0",
        "contract": 1,
        "entrypoint": "adapter:DemoAdapter",
        "capabilities": ["health"],
    }
    data.update(overrides)
    return data


def write_adapter_dir(tmp_path: Path, data: Any, source: str | None = ADAPTER_SOURCE) -> Path:
    adapter_dir = tmp_path / "adapters" / "demo"
    adapter_dir.mkdir(parents=True, exist_ok=True)
    (adapter_dir / "manifest.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    if source is not None:
        (adapter_dir / "adapter.py").write_text(source, encoding="utf-8")
    return adapter_dir


def test_loads_manifest_and_entrypoint_class(tmp_path: Path) -> None:
    adapter_dir = write_adapter_dir(tmp_path, manifest_data())

    manifest, adapter_class = load_adapter(adapter_dir)

    assert manifest.id == "demo"
    assert adapter_class.__name__ == "DemoAdapter"
    assert adapter_class.adapter_id == "demo"


def test_missing_module_file_raises(tmp_path: Path) -> None:
    adapter_dir = write_adapter_dir(
        tmp_path, manifest_data(entrypoint="missing:DemoAdapter"), source=None
    )

    with pytest.raises(ManifestError) as excinfo:
        load_adapter(adapter_dir)

    message = str(excinfo.value)
    assert "manifest.yaml" in message
    assert "missing.py" in message


def test_missing_class_raises(tmp_path: Path) -> None:
    adapter_dir = write_adapter_dir(
        tmp_path, manifest_data(), source="class SomethingElse:\n    pass\n"
    )

    with pytest.raises(ManifestError) as excinfo:
        load_adapter(adapter_dir)

    message = str(excinfo.value)
    assert "manifest.yaml" in message
    assert "DemoAdapter" in message


def test_broken_module_raises_manifest_error(tmp_path: Path) -> None:
    adapter_dir = write_adapter_dir(
        tmp_path, manifest_data(), source="raise RuntimeError('boom')\n"
    )

    with pytest.raises(ManifestError) as excinfo:
        load_adapter(adapter_dir)

    message = str(excinfo.value)
    assert "manifest.yaml" in message
    assert "RuntimeError" in message
