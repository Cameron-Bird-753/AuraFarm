"""Transitive service dependencies."""

from __future__ import annotations

from collections import deque

from .models import Inventory


def dependencies(inv: Inventory, service_id: str) -> list[str]:
    """Return every transitive dependency of ``service_id``, nearest first.

    Walked breadth-first, so direct dependencies come before their own
    dependencies and no id appears twice. Raises ``KeyError`` when
    ``service_id`` is not in ``inv``; cycles are rejected by
    :func:`aurafarm_hub.inventory.load_inventory`.
    """
    service = inv.service(service_id)
    ordered: list[str] = []
    seen = {service_id}
    queue = deque(service.depends_on)
    while queue:
        current = queue.popleft()
        if current in seen:
            continue
        seen.add(current)
        ordered.append(current)
        queue.extend(inv.service(current).depends_on)
    return ordered
