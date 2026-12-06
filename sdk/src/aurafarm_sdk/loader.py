"""Import an adapter class from its folder, driven by its manifest."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from .manifest import Manifest, ManifestError, load_manifest


def load_adapter(adapter_dir: Path) -> tuple[Manifest, type]:
    """Load ``<adapter_dir>/manifest.yaml`` and its entrypoint class.

    Returns ``(manifest, adapter_class)``. A missing module file or class raises
    ``ManifestError`` naming the manifest and what is missing.
    """
    manifest_path = adapter_dir / "manifest.yaml"
    manifest = load_manifest(manifest_path)
    module_name, _, class_name = manifest.entrypoint.partition(":")
    module_path = adapter_dir / f"{module_name}.py"
    if not module_path.is_file():
        raise ManifestError(
            f"{manifest_path}: entrypoint: module file {module_path.name!r} not found"
        )
    spec = importlib.util.spec_from_file_location(f"aurafarm_adapter_{manifest.id}", module_path)
    if spec is None or spec.loader is None:
        raise ManifestError(
            f"{manifest_path}: entrypoint: cannot build an import spec for {module_path.name!r}"
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise ManifestError(
            f"{manifest_path}: entrypoint: cannot import {module_path.name!r}: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    adapter_class = getattr(module, class_name, None)
    if not isinstance(adapter_class, type):
        raise ManifestError(
            f"{manifest_path}: entrypoint: class {class_name!r} not found in {module_path.name!r}"
        )
    return manifest, adapter_class
