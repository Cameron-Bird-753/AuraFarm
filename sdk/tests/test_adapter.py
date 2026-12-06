"""Tests for the runtime-checkable Adapter protocol."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from aurafarm_sdk.adapter import Adapter
from aurafarm_sdk.models import Health, HealthStatus
from aurafarm_sdk.secrets import SecretReader


class TinyAdapter:
    """Minimal in-test adapter: only the required members."""

    adapter_id = "tiny"
    instance = "one"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: SecretReader) -> None:
        self.instance = instance
        self.config = config
        self.secrets = secrets

    async def health(self) -> Health:
        return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))


class AdapterWithoutHealth:
    """Looks like an adapter but has no ``health`` method."""

    adapter_id = "tiny"
    instance = "one"


class AdapterWithoutInstance:
    """Has ``health`` but no ``instance`` attribute."""

    adapter_id = "tiny"

    async def health(self) -> Health:
        return Health(status=HealthStatus.UP, checked_at=datetime.now(UTC))


def test_adapter_class_satisfies_the_protocol() -> None:
    adapter = TinyAdapter("one", {}, object())  # type: ignore[arg-type]

    assert isinstance(adapter, Adapter)


def test_object_without_health_does_not_satisfy_the_protocol() -> None:
    assert not isinstance(AdapterWithoutHealth(), Adapter)


def test_object_without_instance_does_not_satisfy_the_protocol() -> None:
    assert not isinstance(AdapterWithoutInstance(), Adapter)


def test_secret_reader_protocol_is_structural() -> None:
    class Reader:
        def get(self, name: str) -> str:
            return "value"

    assert isinstance(Reader(), SecretReader)
