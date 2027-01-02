"""Demo adapter: serves a fake homelab recorded in YAML fixtures.

The adapter never touches the network and never reads a secret. Every instance
loads ``fixtures/<fixture>.yaml`` (``config["fixture"]``, defaulting to the
instance name) from the folder next to this file and turns its native ids into
GlobalIds of the form ``demo:<instance>:<native_id>``.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from aurafarm_sdk.activity import Activity
from aurafarm_sdk.ids import format_id, parse_id
from aurafarm_sdk.models import (
    Check,
    Entity,
    ErrorCode,
    Health,
    HealthStatus,
    Metric,
    State,
)
from aurafarm_sdk.secrets import SecretReader

#: Fixtures live next to this module, so loading works from any cwd.
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

#: A fixture key with this ending holds hours before now; it becomes the time itself.
_HOURS_AGO = "_hours_ago"


class DemoAdapter:
    """Contract v1 adapter backed by a recorded YAML fixture."""

    adapter_id = "demo"

    def __init__(self, instance: str, config: Mapping[str, Any], secrets: SecretReader) -> None:
        self.instance = instance
        self._config = config
        self._secrets = secrets
        fixture = str(config.get("fixture", instance))
        self._fixture_path = FIXTURES_DIR / f"{fixture}.yaml"
        self._fixture: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        """Read and cache the fixture with ``yaml.safe_load``."""
        if self._fixture is None:
            text = self._fixture_path.read_text(encoding="utf-8")
            data = yaml.safe_load(text)
            if not isinstance(data, dict):
                raise ValueError(f"{self._fixture_path}: fixture must be a mapping")
            self._fixture = data
        return self._fixture

    def _global_id(self, native_id: str) -> str:
        return format_id(self.adapter_id, self.instance, native_id)

    def _native_id(self, entity_id: str) -> str:
        """Return the native id of a GlobalId owned by this instance."""
        adapter, instance, native_id = parse_id(entity_id)
        if adapter != self.adapter_id or instance != self.instance:
            raise KeyError(entity_id)
        return native_id

    async def health(self) -> Health:
        raw = self._load().get("health") or {}
        reason = raw.get("reason")
        return Health(
            status=HealthStatus(raw["status"]),
            reason=ErrorCode(reason) if reason else None,
            detail=raw.get("detail"),
            checked_at=datetime.now(UTC),
        )

    async def discover(self) -> list[Entity]:
        return [
            Entity(
                id=self._global_id(str(item["native_id"])),
                kind=str(item["kind"]),
                name=str(item["name"]),
                attributes=dict(item.get("attributes") or {}),
            )
            for item in self._load().get("entities", [])
        ]

    async def state(self, entity_id: str) -> State:
        native_id = self._native_id(entity_id)
        states = self._load().get("states") or {}
        if native_id not in states:
            raise KeyError(entity_id)
        return State(
            entity_id=entity_id,
            data=dict(states[native_id]),
            observed_at=datetime.now(UTC),
        )

    async def metrics(self) -> list[Metric]:
        metrics: list[Metric] = []
        for item in self._load().get("metrics", []):
            native_id = item.get("native_id")
            metrics.append(
                Metric(
                    name=str(item["name"]),
                    value=float(item["value"]),
                    unit=item.get("unit"),
                    entity_id=self._global_id(str(native_id)) if native_id else None,
                )
            )
        return metrics

    async def checks(self) -> list[Check]:
        return [
            Check(
                id=str(item["id"]),
                name=str(item["name"]),
                description=str(item.get("description", "")),
            )
            for item in self._load().get("checks", [])
        ]

    async def activity(self) -> Activity:
        return Activity.model_validate(
            self._resolve(self._load().get("activity") or {}, datetime.now(UTC))
        )

    def _resolve(self, value: Any, now: datetime) -> Any:
        """Fill in what a fixture cannot hold: GlobalIds and times close to now."""
        if isinstance(value, list):
            return [self._resolve(item, now) for item in value]
        if not isinstance(value, dict):
            return value
        resolved: dict[str, Any] = {}
        for key, item in value.items():
            if key == "native_id":
                resolved["entity_id"] = self._global_id(str(item))
            elif key.endswith(_HOURS_AGO):
                moment = now - timedelta(hours=float(item))
                resolved[key.removesuffix(_HOURS_AGO)] = moment
            else:
                resolved[key] = self._resolve(item, now)
        return resolved
