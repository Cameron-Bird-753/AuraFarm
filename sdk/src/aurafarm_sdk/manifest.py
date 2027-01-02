"""Adapter manifest schema and loader.

The manifest declares what an adapter is and what it needs; the hub checks it
before installing or starting the adapter. Validation errors raise
``ManifestError`` with a message that names the manifest file and the field.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import CONTRACT_VERSION
from .ids import SLUG_PATTERN
from .models import ActionSpec


class ManifestError(ValueError):
    """A manifest is missing, unreadable or invalid."""


class Capability(StrEnum):
    """Optional features an adapter can declare."""

    DISCOVER = "discover"
    HEALTH = "health"
    STATE = "state"
    METRICS = "metrics"
    LOGS = "logs"
    ACTIONS = "actions"
    CHECKS = "checks"
    WIDGETS = "widgets"
    ACTIVITY = "activity"


class Manifest(BaseModel):
    """Parsed adapter manifest (contract v1)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=SLUG_PATTERN)
    name: str
    version: str
    contract: int
    entrypoint: str
    category: list[str] = Field(default_factory=list)
    multi_instance: bool = False
    config_schema: str | None = None
    auth: list[str] = Field(default_factory=list)
    secrets: list[str] = Field(default_factory=list)
    network: list[str] = Field(default_factory=list)
    capabilities: list[Capability]
    actions: list[ActionSpec] = Field(default_factory=list)
    widgets: list[str] = Field(default_factory=list)
    log_sources: list[dict[str, Any]] = Field(default_factory=list)
    backup: dict[str, Any] | None = None
    supported_versions: str | None = None

    @field_validator("contract")
    @classmethod
    def _contract_version(cls, value: int) -> int:
        if value != CONTRACT_VERSION:
            raise ValueError(f"must be {CONTRACT_VERSION}")
        return value

    @field_validator("entrypoint")
    @classmethod
    def _entrypoint_shape(cls, value: str) -> str:
        module, sep, class_name = value.partition(":")
        if (
            not sep
            or not module
            or "/" in module
            or "\\" in module
            or ":" in class_name
            or not class_name.isidentifier()
        ):
            raise ValueError('must be "<module file stem>:<ClassName>"')
        return value

    @field_validator("capabilities")
    @classmethod
    def _health_capability_required(cls, value: list[Capability]) -> list[Capability]:
        if Capability.HEALTH not in value:
            raise ValueError("must include 'health'")
        return value


def _format_error(error: Mapping[str, Any]) -> str:
    """Render one pydantic error as ``field: message``."""
    location = ".".join(str(part) for part in error["loc"]) or "<root>"
    message = str(error["msg"])
    prefix = "Value error, "
    if message.startswith(prefix):
        message = message[len(prefix) :]
    return f"{location}: {message}"


def load_manifest(path: Path) -> Manifest:
    """Read ``path`` with ``yaml.safe_load`` and validate it as a manifest."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"{path}: cannot read manifest: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ManifestError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError(f"{path}: manifest must be a mapping at the top level")
    try:
        return Manifest.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(_format_error(error) for error in exc.errors())
        raise ManifestError(f"{path}: {details}") from exc
