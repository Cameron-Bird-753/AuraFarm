"""Takes lines from the receiver and the hub, and writes them to the store at a bounded rate.

See ``docs/architecture/logs-spec.md`` section 6. Lines wait in two bounded queues, one for the
network and one for the hub's own events; a second thread cleans and writes them.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aurafarm_hub.logs.clean import clean_name, clean_text
from aurafarm_hub.logs.parse import SEVERITIES, parse_message
from aurafarm_hub.logs.pattern import pattern_key
from aurafarm_hub.logs.senders import Senders, sender_address
from aurafarm_hub.store.logs import LogLine, LogStore, LogStoreError

logger = logging.getLogger(__name__)

#: Lines from the network, and events of the hub, that may wait.
MAX_WAITING = 5000
MAX_EVENTS = 1000
#: Lines per transaction, and the seconds between two.
BATCH = 100
WRITE_SECONDS = 0.1
#: Seconds between two looks for old lines while nothing arrives.
TRIM_SECONDS = 60.0
#: Seconds between two warnings about a database that refuses lines.
_WARN_SECONDS = 60.0

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def to_ms(moment: datetime) -> int:
    """Milliseconds since 1970 in UTC."""
    return (moment - _EPOCH) // timedelta(milliseconds=1)


def from_ms(milliseconds: int) -> datetime:
    """The moment of :func:`to_ms`."""
    return _EPOCH + timedelta(milliseconds=milliseconds)


@dataclass(slots=True)
class Counts:
    """What happened since the hub started. Each number is written by one thread only."""

    received: int = 0
    refused: int = 0
    queue_full: int = 0
    events_lost: int = 0
    write_failed: int = 0
    cut: int = 0
    stored: int = 0


@dataclass(frozen=True, slots=True)
class _Raw:
    received: datetime
    source: str
    peer: str
    data: bytes
    cut: bool


@dataclass(frozen=True, slots=True)
class HubEvent:
    """Something the hub itself has to say."""

    at: datetime
    severity: str
    text: str
    host: str | None = None
    service: str | None = None
    source: str = "hub"
    app: str | None = None


class Collector:
    """Queues, the writing thread and the counters."""

    def __init__(
        self,
        store: LogStore,
        senders: Senders,
        redact: Callable[[str], str],
        *,
        max_days: int,
        max_rows: int,
    ) -> None:
        self.counts = Counts()
        self.last_refused: str | None = None
        self.max_days = max_days
        self.max_rows = max_rows
        self._store = store
        self._senders = senders
        self._redact = redact
        self._lines: deque[_Raw] = deque()
        self._events: deque[HubEvent] = deque()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_trim = 0.0
        self._next_warning = 0.0

    @property
    def waiting(self) -> int:
        """Lines that are not written yet."""
        return len(self._lines) + len(self._events)

    def deliver(self, source: str, peer: str, data: bytes, cut: bool) -> None:
        """Queue a line from the network, or count it as dropped (the receiver's thread)."""
        self.counts.received += 1
        if len(self._lines) >= MAX_WAITING:
            self.counts.queue_full += 1
        else:
            self._lines.append(_Raw(datetime.now(UTC), source, peer, data, cut))

    def refuse(self, peer: str) -> None:
        """Count a line from a sender that is not allowed (the receiver's thread)."""
        self.counts.refused += 1
        self.last_refused = peer

    def event(self, event: HubEvent) -> None:
        """Queue an event of the hub (the event loop's thread)."""
        if len(self._events) >= MAX_EVENTS:
            self.counts.events_lost += 1
        else:
            self._events.append(event)

    def start(self) -> None:
        """Start the writing thread."""
        self._thread = threading.Thread(target=self._run, name="aurafarm-logs", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Write what still waits, while the database takes it, and end the thread."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        self.flush()

    def flush(self) -> None:
        """Write everything that waits now; stop at the first batch that fails."""
        while self.waiting:
            failed = self.counts.write_failed
            self.write_batch()
            if self.counts.write_failed != failed:
                return

    def _run(self) -> None:
        while not self._stop.wait(WRITE_SECONDS):
            try:
                self.write_batch()
            except Exception:  # a bug with one line must not end the log for good
                self.counts.write_failed += 1
                self._warn("writing log lines failed")

    def write_batch(self) -> None:
        """Clean and store up to :data:`BATCH` waiting lines, and delete old ones."""
        lines: list[LogLine] = []
        while self._events and len(lines) < BATCH:
            lines.append(self.event_line(self._events.popleft()))
        while self._lines and len(lines) < BATCH:
            raw = self._lines.popleft()
            try:
                lines.append(self._network_line(raw))
            except Exception:
                self.counts.write_failed += 1
                self._warn("a log line could not be read")
        if lines or time.monotonic() >= self._next_trim:
            self.write(lines)

    def write(self, lines: Sequence[LogLine]) -> None:
        """Store ``lines`` in one transaction; a refusal is counted, not raised."""
        oldest = to_ms(datetime.now(UTC) - timedelta(days=self.max_days))
        try:
            more = self._store.add(lines, oldest_ms=oldest, max_rows=self.max_rows)
        except LogStoreError:
            self.counts.write_failed += len(lines)
            self._warn("the database refused log lines")
            more = False
        else:
            self.counts.stored += len(lines)
        self._next_trim = time.monotonic() + (0.0 if more else TRIM_SECONDS)

    def _warn(self, text: str) -> None:
        now = time.monotonic()
        if now >= self._next_warning:
            self._next_warning = now + _WARN_SECONDS
            logger.warning("%s", text, exc_info=True)

    def _network_line(self, raw: _Raw) -> LogLine:
        message = parse_message(raw.data, raw.received)
        text, cut = clean_text(message.text, self._redact, cut=raw.cut)
        self.counts.cut += cut
        app = clean_name(message.app, self._redact)
        claimed_host = clean_name(message.claimed_host, self._redact)
        sender = sender_address(raw.peer)
        host = self._senders.host_of(sender, claimed_host)
        return LogLine(
            received_ms=to_ms(raw.received),
            claimed_at=message.claimed_at,
            source=raw.source,
            sender=None if sender is None else str(sender),
            claimed_host=claimed_host,
            host=host,
            service=self._senders.service_of(host, app),
            app=app,
            severity=message.severity,
            text=text,
            pattern=pattern_key(app, text),
        )

    def event_line(self, event: HubEvent) -> LogLine:
        """The cleaned line of an event."""
        text, _ = clean_text(event.text, self._redact)
        return LogLine(
            received_ms=to_ms(event.at),
            claimed_at=None,
            source=event.source,
            sender=None,
            claimed_host=None,
            host=event.host,
            service=event.service,
            app=event.app,
            severity=SEVERITIES.index(event.severity),
            text=text,
            pattern=pattern_key(event.app, text),
        )
