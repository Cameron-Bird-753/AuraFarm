"""Shared fixtures for the Proxmox adapter tests (fixtures, not imports: importlib mode)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from aurafarm_sdk.loader import load_adapter
from aurafarm_sdk.manifest import Manifest

ADAPTER_DIR = Path(__file__).resolve().parents[1]

#: A fictional but well-formed token; never a real one.
FAKE_TOKEN = "aurafarm@pve!hub=00000000-0000-0000-0000-000000000000"


class FakeSecrets:
    """Secret reader that counts ``get`` calls and holds one value or none."""

    def __init__(self, value: str | None) -> None:
        self.value = value
        self.calls = 0

    def get(self, name: str) -> str:
        self.calls += 1
        if self.value is None:
            raise LookupError(name)
        return self.value


@pytest.fixture(scope="session")
def loaded() -> tuple[Manifest, type]:
    return load_adapter(ADAPTER_DIR)


@pytest.fixture
def sample_dir() -> Path:
    return ADAPTER_DIR / "fixtures" / "http" / "sample"


@pytest.fixture
def fake_token() -> str:
    return FAKE_TOKEN


@pytest.fixture
def make_secrets() -> Callable[[str | None], FakeSecrets]:
    return FakeSecrets


@pytest.fixture
def make_adapter(loaded: tuple[Manifest, type]) -> Callable[..., Any]:
    """Return a builder ``(transport, *, secrets=..., instance=..., config=...)``."""
    _, adapter_class = loaded

    def build(
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        secrets: FakeSecrets | None = None,
        instance: str = "sample",
        config: dict[str, Any] | None = None,
    ) -> Any:
        cfg = (
            config if config is not None else {"http": {"base_url": "https://pve.example.invalid"}}
        )
        reader = secrets if secrets is not None else FakeSecrets(FAKE_TOKEN)
        return adapter_class(instance, cfg, reader, transport=transport)

    return build
