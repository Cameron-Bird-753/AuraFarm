"""Tests for GlobalId formatting and parsing."""

from __future__ import annotations

import pytest
from aurafarm_sdk.ids import format_id, parse_id


def test_round_trip() -> None:
    value = format_id("proxmox", "pve2", "vm/105")

    assert value == "proxmox:pve2:vm/105"
    assert parse_id(value) == ("proxmox", "pve2", "vm/105")


def test_proxmox_vm_id_parses_to_three_parts() -> None:
    assert parse_id("proxmox:pve2:vm/105") == ("proxmox", "pve2", "vm/105")


def test_native_id_keeps_its_colons() -> None:
    assert parse_id("demo:pve1:net:eth0") == ("demo", "pve1", "net:eth0")


@pytest.mark.parametrize(
    "adapter",
    ["proxmox", "demo", "a1", "a" * 63],
)
def test_valid_adapter_and_instance_slugs(adapter: str) -> None:
    assert format_id(adapter, adapter, "native") == f"{adapter}:{adapter}:native"


@pytest.mark.parametrize(
    "adapter",
    ["", "Proxmox", "bad_", "-bad", "bad ", "a" * 64],
)
def test_bad_adapter_raises(adapter: str) -> None:
    with pytest.raises(ValueError, match="adapter"):
        format_id(adapter, "pve1", "vm/105")


@pytest.mark.parametrize(
    "instance",
    ["", "Pve1", "pve_1", "-pve1", "pve1 ", "a" * 64],
)
def test_bad_instance_raises(instance: str) -> None:
    with pytest.raises(ValueError, match="instance"):
        format_id("proxmox", instance, "vm/105")


@pytest.mark.parametrize("native_id", ["", None, 105])
def test_bad_native_id_raises(native_id: object) -> None:
    with pytest.raises(ValueError, match="native_id"):
        format_id("proxmox", "pve1", native_id)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "value",
    ["proxmox:pve1", "proxmox", "proxmox:pve1:", ":pve1:vm/105", "proxmox::vm/105"],
)
def test_parse_bad_value_raises(value: str) -> None:
    with pytest.raises(ValueError):
        parse_id(value)


def test_parse_requires_a_string() -> None:
    with pytest.raises(ValueError, match="string"):
        parse_id(105)  # type: ignore[arg-type]
