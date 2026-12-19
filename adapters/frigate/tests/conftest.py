"""Shared fixtures for the Frigate adapter tests (fixtures, not imports: importlib mode)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from aurafarm_sdk.loader import load_adapter
from aurafarm_sdk.manifest import Manifest

ADAPTER_DIR = Path(__file__).resolve().parents[1]

#: Fictional credentials; never real ones.
FAKE_USER = "aurafarm-user"
FAKE_PASSWORD = "fake-password-0000"

BASE_CONFIG: dict[str, Any] = {"http": {"base_url": "https://frigate.example.invalid:8971"}}


class FakeSecrets:
    """Secret reader with ``username`` and ``password``; counts calls; may be empty."""

    def __init__(self, values: dict[str, str] | None, error: type[Exception] = LookupError) -> None:
        self.values = values
        self.error = error
        self.calls = 0

    def get(self, name: str) -> str:
        self.calls += 1
        if self.values is None or name not in self.values:
            raise self.error(name)
        return self.values[name]


@pytest.fixture(scope="session")
def loaded() -> tuple[Manifest, type]:
    return load_adapter(ADAPTER_DIR)


@pytest.fixture
def sample_dir() -> Path:
    return ADAPTER_DIR / "fixtures" / "http" / "sample"


@pytest.fixture
def fake_password() -> str:
    return FAKE_PASSWORD


@pytest.fixture
def make_secrets() -> Callable[..., FakeSecrets]:
    return FakeSecrets


@pytest.fixture
def good_secrets() -> FakeSecrets:
    return FakeSecrets({"username": FAKE_USER, "password": FAKE_PASSWORD})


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
        reader = (
            secrets
            if secrets is not None
            else FakeSecrets({"username": FAKE_USER, "password": FAKE_PASSWORD})
        )
        return adapter_class(instance, cfg, reader, transport=transport)

    return build
