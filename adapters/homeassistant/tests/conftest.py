"""Shared fixtures for the Home Assistant adapter tests (fixtures, not imports)."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from aurafarm_sdk.loader import load_adapter
from aurafarm_sdk.manifest import Manifest

ADAPTER_DIR = Path(__file__).resolve().parents[1]

#: A fake token; never a real one.
FAKE_TOKEN = "fake-ha-token-0000"

BASE_CONFIG: dict[str, Any] = {"http": {"base_url": "https://ha.example.invalid"}}


class FakeSecrets:
    """Secret reader that counts ``get`` calls and holds one value, or raises."""

    def __init__(self, value: str | None, error: type[Exception] = LookupError) -> None:
        self.value = value
        self.error = error
        self.calls = 0

    def get(self, name: str) -> str:
        self.calls += 1
        if self.value is None:
            raise self.error(name)
        return self.value


@pytest.fixture(scope="session")
def loaded() -> tuple[Manifest, type]:
    return load_adapter(ADAPTER_DIR)


@pytest.fixture(scope="session")
def adapter_module(loaded: tuple[Manifest, type]) -> Any:
    """The adapter's module, for module-level names such as ``_get``."""
    return sys.modules[loaded[1].__module__]


@pytest.fixture
def sample_dir() -> Path:
    return ADAPTER_DIR / "fixtures" / "http" / "sample"


@pytest.fixture
def fake_token() -> str:
    return FAKE_TOKEN


@pytest.fixture
def make_secrets() -> Callable[..., FakeSecrets]:
    return FakeSecrets


@pytest.fixture
def make_adapter(loaded: tuple[Manifest, type]) -> Callable[..., Any]:
    """Return a builder ``(transport, *, secrets=..., instance=..., config=...)``."""
    _, adapter_class = loaded

    def build(
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        secrets: Any = None,
        instance: str = "sample",
        config: dict[str, Any] | None = None,
    ) -> Any:
        cfg = config if config is not None else BASE_CONFIG
        reader = secrets if secrets is not None else FakeSecrets(FAKE_TOKEN)
        return adapter_class(instance, cfg, reader, transport=transport)

    return build
