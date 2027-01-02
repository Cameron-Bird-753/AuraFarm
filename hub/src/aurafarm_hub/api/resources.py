"""Host and storage use, built from the adapters' ``metrics()``.

See ``docs/architecture/hub-api-spec.md`` section 2.
"""

from __future__ import annotations

import math
from typing import Any

from aurafarm_sdk.ids import parse_id
from aurafarm_sdk.manifest import Capability
from aurafarm_sdk.models import ErrorCode, Metric
from fastapi import APIRouter, Request

from aurafarm_hub.inventory import Inventory
from aurafarm_hub.registry import MetricsError, Registry, ask_each

router = APIRouter()

#: Bytes per unit; a size in any other unit is skipped.
_UNITS = {"bytes": 1, "MiB": 1024**2, "GiB": 1024**3}
#: The (used, total) metric names that make a storage row.
_STORAGE_PAIRS = (("disk_used", "disk_total"), ("storage_used", "storage_total"))


def _bytes(metric: Metric | None) -> int | None:
    if metric is None or metric.unit not in _UNITS:
        return None
    size = metric.value * _UNITS[metric.unit]
    return int(size) if math.isfinite(size) else None


def _by_entity(metrics: list[Metric]) -> dict[str, dict[str, Metric]]:
    grouped: dict[str, dict[str, Metric]] = {}
    for metric in metrics:
        if metric.entity_id is not None:
            grouped.setdefault(metric.entity_id, {})[metric.name] = metric
    return grouped


def _host_row(
    inventory: Inventory,
    registry: Registry,
    key: str,
    entity_id: str,
    values: dict[str, Metric],
) -> dict[str, Any] | None:
    _, _, native = parse_id(entity_id)
    cpu = values.get("cpu_usage")
    if not native.startswith("node/") or cpu is None or cpu.unit != "ratio":
        return None
    if not math.isfinite(cpu.value * 100):
        return None
    host = next((item for item in inventory.hosts if item.entity == entity_id), None)
    node = registry.redact(native.removeprefix("node/"))
    return {
        "id": host.id if host is not None else node,
        "name": host.name if host is not None else node,
        "instance": key,
        "cpu_pct": round(cpu.value * 100, 1),
        "memory_used_bytes": _bytes(values.get("memory_used")),
        "memory_total_bytes": _bytes(values.get("memory_total")),
        "cpu_history": registry.cpu_history(entity_id),
    }


def _storage_row(
    inventory: Inventory, registry: Registry, entity_id: str, values: dict[str, Metric]
) -> dict[str, Any] | None:
    for used_name, total_name in _STORAGE_PAIRS:
        used = _bytes(values.get(used_name))
        total = _bytes(values.get(total_name))
        if used is None or total is None:
            continue
        adapter, instance, native = parse_id(entity_id)
        parts = native.split("/")
        host = instance
        name = "/".join(parts[1:]) or native
        if adapter == "proxmox" and len(parts) == 3:
            node = f"{adapter}:{instance}:node/{parts[1]}"
            known = next((item for item in inventory.hosts if item.entity == node), None)
            host = known.id if known is not None else parts[1]
            name = parts[2]
        return {
            "id": registry.redact(entity_id),
            "name": registry.redact(name),
            "host": registry.redact(host),
            "used_bytes": used,
            "total_bytes": total,
        }
    return None


async def _collect(registry: Registry, key: str) -> tuple[list[Metric], str | None]:
    try:
        return await registry.metrics(key), None
    except MetricsError as exc:
        return [], exc.reason.value


@router.get("/api/resources")
async def get_resources(request: Request) -> dict[str, Any]:
    """Return host and storage use; an instance that fails is listed in ``errors``."""
    inventory: Inventory = request.app.state.inventory
    registry: Registry = request.app.state.registry
    keys = sorted(key for key in registry.instances if registry.supports(key, Capability.METRICS))
    hosts: list[dict[str, Any]] = []
    storage: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    answers = await ask_each(
        lambda key: _collect(registry, key), keys, lambda: ([], ErrorCode.TIMEOUT.value)
    )
    for key, (metrics, reason) in answers.items():
        if reason is not None:
            errors.append({"instance": key, "reason": reason})
        for entity_id, values in sorted(_by_entity(metrics).items()):
            host = _host_row(inventory, registry, key, entity_id, values)
            if host is not None:
                hosts.append(host)
            row = _storage_row(inventory, registry, entity_id, values)
            if row is not None:
                storage.append(row)
    return {"hosts": hosts, "storage": storage, "wan": None, "errors": errors}
