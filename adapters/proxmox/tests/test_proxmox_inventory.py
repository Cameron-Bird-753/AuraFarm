"""Discover and state tests of the Proxmox adapter (spec section 3)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from aurafarm_sdk.fixtures import ReplayTransport
from aurafarm_sdk.http import AdapterHttpError
from aurafarm_sdk.models import ErrorCode
from aurafarm_sdk.testing import contract_problems

P = "proxmox:sample:"


def resources(items: Any) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api2/json/cluster/resources"
        return httpx.Response(200, json={"data": items})

    return httpx.MockTransport(handler)


async def test_sample_ids_and_kinds(make_adapter, sample_dir) -> None:
    transport = ReplayTransport(sample_dir)

    entities = await make_adapter(transport).discover()

    assert transport.unmatched == []
    assert [(e.id, e.kind, e.name) for e in entities] == [
        (P + "lxc/101", "lxc", "dns-1"),
        (P + "node/pve-sample", "node", "pve-sample"),
        (P + "storage/pve-sample/local", "storage", "local"),
        (P + "storage/pve-sample/local-lvm", "storage", "local-lvm"),
        (P + "vm/100", "vm", "web-1"),
        (P + "vm/105", "vm", "media-1"),
        (P + "vm/9000", "vm", "tmpl-debian"),
    ]


async def test_sample_attributes(make_adapter, sample_dir) -> None:
    entities = {e.id: e for e in await make_adapter(ReplayTransport(sample_dir)).discover()}

    assert entities[P + "node/pve-sample"].attributes == {
        "status": "online",
        "cpus": 8,
        "memory_bytes": 34359738368,
        "uptime_s": 864000,
    }
    template = entities[P + "vm/9000"].attributes
    assert template["template"] is True
    assert template["tags"] == "base;debian"
    assert template["vmid"] == 9000
    assert isinstance(template["vmid"], int)
    web = entities[P + "vm/100"].attributes
    assert web == {
        "node": "pve-sample",
        "vmid": 100,
        "status": "running",
        "cpus": 2,
        "memory_bytes": 2147483648,
        "template": False,
        "tags": None,
    }
    local = entities[P + "storage/pve-sample/local"].attributes
    assert local == {
        "node": "pve-sample",
        "storage": "local",
        "plugin": "dir",
        "content": "iso,vztmpl,backup",
        "shared": False,
        "status": "available",
        "size_bytes": 107374182400,
    }
    assert entities[P + "storage/pve-sample/local-lvm"].attributes["plugin"] == "lvmthin"


async def test_sdn_and_pool_items_are_skipped(make_adapter, sample_dir) -> None:
    ids = [e.id for e in await make_adapter(ReplayTransport(sample_dir)).discover()]

    assert not any("sdn" in i or "pool" in i for i in ids)


async def test_items_missing_key_fields_are_skipped(make_adapter) -> None:
    items = [
        {"type": "qemu", "node": "n1", "name": "no-vmid"},
        {"type": "qemu", "vmid": 7, "name": "no-node"},
        {"type": "storage", "node": "n1"},
        {"type": "node"},
        "junk",
        {"type": "lxc", "node": "n1", "vmid": True},
        {"type": "qemu", "node": "n1", "vmid": 5, "name": "ok"},
    ]

    entities = await make_adapter(resources(items)).discover()

    assert [e.id for e in entities] == [P + "vm/5"]


async def test_nameless_guest_gets_fallback_name(make_adapter) -> None:
    items = [
        {"type": "qemu", "node": "n1", "vmid": 7},
        {"type": "lxc", "node": "n1", "vmid": 8},
    ]

    entities = await make_adapter(resources(items)).discover()

    assert {e.id: e.name for e in entities} == {P + "vm/7": "vm 7", P + "lxc/8": "lxc 8"}


async def test_duplicate_native_id_keeps_first(make_adapter) -> None:
    items = [
        {"type": "qemu", "node": "n1", "vmid": 7, "name": "first"},
        {"type": "qemu", "node": "n2", "vmid": 7, "name": "second"},
    ]

    entities = await make_adapter(resources(items)).discover()

    assert [e.name for e in entities] == ["first"]


@pytest.mark.parametrize("body", [{"data": {"a": 1}}, {"nope": []}, [1]])
async def test_wrong_envelope_raises_degraded(make_adapter, body) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))

    with pytest.raises(AdapterHttpError) as info:
        await make_adapter(transport).discover()

    assert info.value.code is ErrorCode.DEGRADED


async def test_state_of_vm_and_storage(make_adapter, sample_dir) -> None:
    adapter = make_adapter(ReplayTransport(sample_dir))

    vm = await adapter.state(P + "vm/100")
    disk = await adapter.state(P + "storage/pve-sample/local")

    assert vm.entity_id == P + "vm/100"
    assert vm.observed_at.utcoffset().total_seconds() == 0
    assert vm.data == {
        "status": "running",
        "cpu": 0.02,
        "mem": 1073741824,
        "maxmem": 2147483648,
        "disk": 0,
        "maxdisk": 34359738368,
        "uptime": 86400,
    }
    assert disk.data == {
        "status": "available",
        "disk": 5368709120,
        "maxdisk": 107374182400,
    }


@pytest.mark.parametrize(
    "entity_id",
    [
        "proxmox:other:vm/100",
        "demo:sample:vm/100",
        P + "vm/424242",
        P + "storage/pve-sample/missing",
        "not-an-id",
    ],
)
async def test_state_of_foreign_or_unknown_id_raises_key_error(
    make_adapter, sample_dir, entity_id
) -> None:
    adapter = make_adapter(ReplayTransport(sample_dir))

    with pytest.raises(KeyError):
        await adapter.state(entity_id)


async def test_manifest_and_contract(make_adapter, loaded, sample_dir) -> None:
    manifest, _ = loaded
    transport = ReplayTransport(sample_dir)

    problems = await contract_problems(make_adapter(transport), manifest)

    assert problems == []
    assert transport.unmatched == []
    assert [c.value for c in manifest.capabilities] == ["health", "discover", "state"]
