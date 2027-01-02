"""Contract v1 data models.

All models forbid unknown fields so that typos in manifests, fixtures or
adapter responses fail loudly instead of being silently ignored.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .ids import parse_id


class HealthStatus(StrEnum):
    """Overall health of an adapter instance or entity."""

    UP = "up"
    DEGRADED = "degraded"
    DOWN = "down"


class ErrorCode(StrEnum):
    """Reason code attached to a non-``up`` health."""

    UNREACHABLE = "unreachable"
    AUTH_FAILED = "auth_failed"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNSUPPORTED_VERSION = "unsupported_version"
    DEGRADED = "degraded"
    #: Only for one entity (``Adapter.entity_health``): somebody turned it off.
    SWITCHED_OFF = "switched_off"


class Tier(StrEnum):
    """Permission tier of an action."""

    VIEW = "view"
    DIAGNOSE = "diagnose"
    OPERATE = "operate"
    CONFIGURE = "configure"
    ADMIN = "admin"


class Health(BaseModel):
    """Health report returned by ``Adapter.health()``.

    ``reason`` is required unless the status is ``up``.
    """

    model_config = ConfigDict(extra="forbid")

    status: HealthStatus
    reason: ErrorCode | None = None
    detail: str | None = None
    checked_at: datetime

    @model_validator(mode="after")
    def _reason_required_unless_up(self) -> Health:
        if self.status is not HealthStatus.UP and self.reason is None:
            raise ValueError("reason is required when status is not 'up'")
        return self


class Entity(BaseModel):
    """A discoverable thing: host, service, device or interface."""

    model_config = ConfigDict(extra="forbid")

    id: str
    kind: str
    name: str
    attributes: dict[str, str | int | float | bool | None] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _valid_global_id(cls, value: str) -> str:
        parse_id(value)
        return value


class State(BaseModel):
    """Observed state of one entity."""

    model_config = ConfigDict(extra="forbid")

    entity_id: str
    data: dict[str, Any]
    observed_at: datetime


class Metric(BaseModel):
    """A single numeric measurement."""

    model_config = ConfigDict(extra="forbid")

    name: str
    value: float
    unit: str | None = None
    entity_id: str | None = None


class ActionSpec(BaseModel):
    """Declaration of an action an adapter can run."""

    model_config = ConfigDict(extra="forbid")

    id: str
    tier: Tier
    destructive: bool = False
    supports_dry_run: bool = False


class Check(BaseModel):
    """A runbook step an adapter exposes."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str = ""
