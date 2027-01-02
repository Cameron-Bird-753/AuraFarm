"""Everything about logs that lives as long as the hub runs."""

from __future__ import annotations

import logging
from collections.abc import Callable, Container
from datetime import UTC, datetime
from typing import Any, Literal

from aurafarm_hub.config import Settings
from aurafarm_hub.inventory import Inventory
from aurafarm_hub.logs.collector import Collector, from_ms
from aurafarm_hub.logs.demo import SOURCE, demo_events
from aurafarm_hub.logs.events import HubEvents
from aurafarm_hub.logs.networks import parse_allowed
from aurafarm_hub.logs.receiver import SyslogReceiver, bind_problem
from aurafarm_hub.logs.senders import Senders
from aurafarm_hub.store import Store

logger = logging.getLogger(__name__)


class LogFeed:
    """The store for lines, the collector, the hub's events and, when asked for, the receiver."""

    def __init__(
        self,
        settings: Settings,
        inventory: Inventory,
        redact: Callable[[str], str],
        store: Store,
        own_state: Container[str] = frozenset(),
    ) -> None:
        self._settings = settings
        self._inventory = inventory
        self._senders = Senders(inventory, parse_allowed(settings.syslog_allow))
        self.store = store.open_logs()
        self.collector = Collector(
            self.store,
            self._senders,
            redact,
            max_days=settings.log_days,
            max_rows=settings.log_rows,
        )
        self.events = HubEvents(
            inventory,
            self.collector.event,
            # A live hub may open this database later: no real event may seem to be in it.
            SOURCE if settings.mode == "demo" else "hub",
            own_state,
        )
        self.receiver: SyslogReceiver | None = None
        self.problem: str | None = None
        self.started_at = datetime.now(UTC)

    def start(self) -> None:
        """Renew the sample lines, then start the threads. A bad address is not fatal."""
        self.store.delete_source(SOURCE)
        if self._settings.mode == "demo":
            self.collector.write(
                [self.collector.event_line(event) for event in demo_events(self.started_at)]
            )
            # They are not something that happened since the start.
            self.collector.counts.stored = 0
        self.collector.start()
        listen = self._settings.syslog_listen
        if listen is None:
            return
        receiver = SyslogReceiver(
            *listen, self._senders, self.collector.deliver, self.collector.refuse
        )
        try:
            receiver.start()
        except OSError as exc:
            self.problem = bind_problem(exc)
            logger.warning("no syslog on %s: %s (%s)", self._settings.syslog, self.problem, exc)
        else:
            self.receiver = receiver

    def stop(self) -> None:
        """Stop the receiver, write what waits, and close the store."""
        try:
            if self.receiver is not None:
                self.receiver.stop()
            self.collector.stop()
        finally:
            self.store.close()

    def _state(self) -> Literal["off", "on", "failed"]:
        if self._settings.syslog is None:
            return "off"
        return "on" if self.receiver is not None else "failed"

    def status(self) -> dict[str, Any]:
        """What ``GET /api/logs/status`` answers."""
        counts = self.collector.counts
        oldest = self.store.oldest_ms()
        return {
            "receiver": {
                "state": self._state(),
                "listen": self._settings.syslog,
                "error": self.problem,
            },
            "counts": {
                "received": counts.received,
                "refused": counts.refused,
                "dropped": counts.queue_full + counts.events_lost + counts.write_failed,
                "cut": counts.cut,
                "stored": counts.stored,
                "waiting": self.collector.waiting,
            },
            "last_refused": self.collector.last_refused,
            "since": self.started_at.isoformat(),
            "kept": {
                "lines": self.store.rows,
                "max_lines": self._settings.log_rows,
                "max_days": self._settings.log_days,
                "oldest_at": None if oldest is None else from_ms(oldest).isoformat(),
            },
            "hosts": [{"id": host.id, "name": host.name} for host in self._inventory.hosts],
            "services": [
                {"id": service.id, "name": service.name} for service in self._inventory.services
            ],
        }
