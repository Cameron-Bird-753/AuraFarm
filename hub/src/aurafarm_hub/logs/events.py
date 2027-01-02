"""The hub's own log lines: services that change state and adapters that fail."""

from __future__ import annotations

from collections.abc import Callable, Container
from dataclasses import replace
from datetime import UTC, datetime

from aurafarm_sdk.ids import parse_id
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus

from aurafarm_hub.inventory import Inventory, Service
from aurafarm_hub.logs.collector import HubEvent

_SEVERITY = {
    HealthStatus.UP: "info",
    HealthStatus.DEGRADED: "warning",
    HealthStatus.DOWN: "error",
}


class HubEvents:
    """Turns what the registry reports into lines, one per inventory service it concerns."""

    def __init__(
        self,
        inventory: Inventory,
        emit: Callable[[HubEvent], None],
        source: str = "hub",
        own_state: Container[str] = frozenset(),
    ) -> None:
        """``own_state``: entities that have a health of their own, apart from their instance."""
        self._emit = lambda event: emit(replace(event, source=source))
        self._services: dict[str, list[Service]] = {}
        hosts: dict[str, set[str]] = {}
        for service in inventory.services:
            if service.entity is not None:
                key = ":".join(parse_id(service.entity)[:2])
                own = service.entity in own_state
                self._services.setdefault(service.entity if own else key, []).append(service)
                hosts.setdefault(key, set()).add(service.host)
        for host in inventory.hosts:
            if host.entity is not None:
                hosts.setdefault(":".join(parse_id(host.entity)[:2]), set()).add(host.id)
        #: The host of an instance, where the inventory names exactly one.
        self._host = {key: next(iter(ids)) for key, ids in hosts.items() if len(ids) == 1}
        self._host |= {host.entity: host.id for host in inventory.hosts if host.entity in own_state}

    def health_changed(self, key: str, health: Health) -> None:
        """One line per service of ``key``, or one for ``key`` itself."""
        state = f"is {health.status.value}"
        if health.reason is not None and health.reason.value != health.status.value:
            state += f": {health.reason.value}"
        if health.detail:
            state += f" ({health.detail})"
        severity = _SEVERITY[health.status]
        services = self._services.get(key, [])
        for service in services:
            text = f"{service.name} {state}, checked by {key}"
            self._emit(HubEvent(health.checked_at, severity, text, service.host, service.id))
        if not services:
            self._emit(HubEvent(health.checked_at, severity, f"{key} {state}", self._host.get(key)))

    def adapter_result(self, key: str, task: str, reason: ErrorCode | None) -> None:
        """One line when reading something from ``key`` starts to fail or works again."""
        if reason is None:
            text, severity = f"Reading {task} from {key} works again", "info"
        else:
            text, severity = f"Reading {task} from {key} failed: {reason.value}", "warning"
        self._emit(HubEvent(datetime.now(UTC), severity, text, self._host.get(key)))
