"""Metrics tests of the Proxmox adapter (spec section 4)."""

from __future__ import annotations

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.models import ErrorCode

P = "proxmox:sample:"


def resources(items: list) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(200, json={"data": items}))


async def test_sample_metrics(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    metrics = await make_adapter(transport).metrics()

    assert transport.unmatched == []
    got = [(m.entity_id, m.name, m.unit, m.value) for m in metrics]
    assert got == [
        (P + "lxc/101", "cpu_usage", "ratio", 0.01),
        (P + "lxc/101", "memory_used", "bytes", 134217728.0),
        (P + "node/pve-sample", "cpu_usage", "ratio", 0.05),
        (P + "node/pve-sample", "memory_total", "bytes", 34359738368.0),
        (P + "node/pve-sample", "memory_used", "bytes", 4294967296.0),
        (P + "storage/pve-sample/local", "disk_total", "bytes", 107374182400.0),
        (P + "storage/pve-sample/local", "disk_used", "bytes", 5368709120.0),
        (P + "storage/pve-sample/local-lvm", "disk_total", "bytes", 214748364800.0),
        (P + "storage/pve-sample/local-lvm", "disk_used", "bytes", 21474836480.0),
        (P + "vm/100", "cpu_usage", "ratio", 0.02),
        (P + "vm/100", "memory_used", "bytes", 1073741824.0),
    ]


async def test_stopped_guests_and_templates_have_no_metrics(make_adapter, sample_dir) -> None:
    metrics = await make_adapter(ReplayTransport(sample_dir)).metrics()

    ids = {m.entity_id for m in metrics}
    assert P + "vm/105" not in ids
    assert P + "vm/9000" not in ids


async def test_offline_node_has_no_metrics(make_adapter) -> None:
    items = [{"type": "node", "node": "n1", "status": "offline", "cpu": 0.1, "mem": 5}]

    assert await make_adapter(resources(items)).metrics() == []


async def test_missing_bool_and_string_values_are_skipped(make_adapter) -> None:
    items = [
        {"type": "qemu", "node": "n1", "vmid": 1, "status": "running", "cpu": True, "mem": "12"},
        {"type": "qemu", "node": "n1", "vmid": 2, "status": "running", "cpu": 0.5},
        {"type": "storage", "node": "n1", "storage": "s", "disk": "9", "maxdisk": False},
    ]

    metrics = await make_adapter(resources(items)).metrics()

    assert [(m.entity_id, m.name, m.value) for m in metrics] == [(P + "vm/2", "cpu_usage", 0.5)]


async def test_a_malformed_token_is_auth_failed(make_adapter, make_secrets, sample_dir) -> None:
    adapter = make_adapter(ReplayTransport(sample_dir), secrets=make_secrets("nonsense"))

    with pytest.raises(AdapterHttpError) as error:
        await adapter.metrics()

    assert error.value.code is ErrorCode.AUTH_FAILED
    assert "nonsense" not in str(error.value)
