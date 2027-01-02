"""Tests for contract v1 models."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from aurafarm_sdk.models import (
    ActionSpec,
    Check,
    Entity,
    ErrorCode,
    Health,
    HealthStatus,
    Metric,
    State,
    Tier,
)
from pydantic import ValidationError

CHECKED_AT = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def test_enums_have_the_expected_values() -> None:
    assert [status.value for status in HealthStatus] == ["up", "degraded", "down"]
    assert [code.value for code in ErrorCode] == [
        "unreachable",
        "auth_failed",
        "timeout",
        "rate_limited",
        "unsupported_version",
        "degraded",
        "switched_off",
    ]
    assert [tier.value for tier in Tier] == [
        "view",
        "diagnose",
        "operate",
        "configure",
        "admin",
    ]


def test_health_up_needs_no_reason() -> None:
    health = Health(status=HealthStatus.UP, checked_at=CHECKED_AT)

    assert health.status is HealthStatus.UP
    assert health.reason is None


def test_health_down_requires_a_reason() -> None:
    with pytest.raises(ValidationError, match="reason"):
        Health(status=HealthStatus.DOWN, checked_at=CHECKED_AT)


def test_health_degraded_requires_a_reason() -> None:
    with pytest.raises(ValidationError, match="reason"):
        Health(status=HealthStatus.DEGRADED, checked_at=CHECKED_AT)


def test_health_with_reason_and_detail() -> None:
    health = Health(
        status=HealthStatus.DOWN,
        reason=ErrorCode.UNREACHABLE,
        detail="connection refused",
        checked_at=CHECKED_AT,
    )

    assert health.reason is ErrorCode.UNREACHABLE
    assert health.detail == "connection refused"


def test_health_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        Health(status=HealthStatus.UP, checked_at=CHECKED_AT, extra=1)  # type: ignore[call-arg]


def test_entity_accepts_a_valid_global_id() -> None:
    entity = Entity(id="proxmox:pve2:vm/105", kind="vm", name="web-1")

    assert entity.id == "proxmox:pve2:vm/105"
    assert entity.attributes == {}


def test_entity_rejects_an_invalid_global_id() -> None:
    with pytest.raises(ValidationError, match="id"):
        Entity(id="not-a-global-id", kind="vm", name="web-1")

    with pytest.raises(ValidationError, match="id"):
        Entity(id="Proxmox:pve2:vm/105", kind="vm", name="web-1")


def test_state_metric_action_and_check_models() -> None:
    state = State(
        entity_id="proxmox:pve2:vm/105", data={"status": "running"}, observed_at=CHECKED_AT
    )
    metric = Metric(name="cpu", value=12.5, unit="percent", entity_id="proxmox:pve2:vm/105")
    action = ActionSpec(id="restart", tier=Tier.OPERATE, destructive=True)
    check = Check(id="ping", name="Ping host")

    assert state.data == {"status": "running"}
    assert metric.value == 12.5
    assert action.tier is Tier.OPERATE and action.destructive is True
    assert check.description == ""
