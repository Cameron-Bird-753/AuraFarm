"""The syslog receiver: one thread that reads UDP and TCP at a bounded rate.

It only takes bytes off the sockets, checks who sent them and hands them on. Reading stops for
the rest of a time slice once :data:`READS_PER_SLICE` lines were read, so a flood costs the hub
a fixed share of one processor and no more. See ``docs/architecture/logs-spec.md`` section 3.
"""

from __future__ import annotations

import errno
import logging
import selectors
import socket
import threading
import time
from collections.abc import Callable
from contextlib import suppress

from aurafarm_hub.logs.senders import Senders

logger = logging.getLogger(__name__)

#: Longest line that is kept, in bytes.
MAX_LINE = 4096
#: Lines read per time slice, and its length in seconds.
READS_PER_SLICE = 100
SLICE_SECONDS = 0.01
#: TCP connections at the same time.
MAX_CONNECTIONS = 32
#: Receive buffer asked of the system, so a short burst is not lost.
_SOCKET_BUFFER = 1 << 20
#: A datagram is never larger, and Windows drops one that does not fit.
_DATAGRAM = 65535
#: Small, because it may hold as many empty lines as bytes.
_TCP_READ = 512
_WAIT_SECONDS = 0.2

#: ``deliver(source, peer, data, cut)``
Deliver = Callable[[str, str, bytes, bool], None]

_BIND_ERRORS = {
    errno.EADDRINUSE: "another program uses this port",
    errno.EACCES: "no permission for this port; below 1024 it needs extra rights",
    errno.EADDRNOTAVAIL: "this machine does not have that address",
}


def bind_problem(error: OSError) -> str:
    """Why the address cannot be used, in plain words."""
    # Windows has its own numbers: 10013, 10048 and 10049.
    code = {10013: errno.EACCES, 10048: errno.EADDRINUSE, 10049: errno.EADDRNOTAVAIL}.get(
        error.errno or 0, error.errno
    )
    return _BIND_ERRORS.get(code or 0, "the address cannot be used")


class Framer:
    """Cut a TCP stream into lines: one per newline, or ``<length> <line>`` (RFC 6587)."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        #: Bytes of a long counted line that are still to be thrown away.
        self._skip = 0
        #: Whether the rest of a long line is thrown away up to its newline.
        self._skip_line = False

    def feed(self, data: bytes) -> list[tuple[bytes, bool]]:
        """Every complete line so far, each with whether it was cut."""
        self._buffer += data
        lines: list[tuple[bytes, bool]] = []
        while self._buffer and self._next(lines):
            pass
        return lines

    def _next(self, lines: list[tuple[bytes, bool]]) -> bool:
        """Take one step; ``False`` when more bytes are needed."""
        buffer = self._buffer
        if self._skip:
            taken = min(self._skip, len(buffer))
            del buffer[:taken]
            self._skip -= taken
            return True
        if not self._skip_line and 0x31 <= buffer[0] <= 0x39:
            space = buffer.find(b" ", 0, 8)
            digits = bytes(buffer[: space if space > 0 else 8])
            if digits.isdigit():
                if space < 0:
                    # Up to seven digits may still be a length.
                    return len(buffer) >= 8 and self._line(lines)
                if len(buffer) == space + 1:
                    return False
                if buffer[space + 1] == 0x3C:  # "<", so the number is a length
                    return self._counted(lines, int(digits), space + 1)
        return self._line(lines)

    def _counted(self, lines: list[tuple[bytes, bool]], length: int, start: int) -> bool:
        kept = min(length, MAX_LINE)
        if len(self._buffer) < start + kept:
            return False
        lines.append((bytes(self._buffer[start : start + kept]), length > kept))
        del self._buffer[: start + kept]
        self._skip = length - kept
        return True

    def _line(self, lines: list[tuple[bytes, bool]]) -> bool:
        end = self._buffer.find(b"\n")
        if self._skip_line:
            del self._buffer[: len(self._buffer) if end < 0 else end + 1]
            self._skip_line = end < 0
            return True
        if end < 0 and len(self._buffer) <= MAX_LINE:
            return False
        kept = len(self._buffer) if end < 0 else end
        lines.append((bytes(self._buffer[: min(kept, MAX_LINE)]), kept > MAX_LINE))
        del self._buffer[: len(self._buffer) if end < 0 else end + 1]
        self._skip_line = end < 0
        return True


class _Connection:
    def __init__(self, peer: str) -> None:
        self.peer = peer
        self.framer = Framer()
        self.last = time.monotonic()
        self.read_at = self.last


class SyslogReceiver:
    """Listens on one address, UDP and TCP, from :meth:`start` to :meth:`stop`."""

    def __init__(
        self,
        address: str,
        port: int,
        senders: Senders,
        deliver: Deliver,
        refuse: Callable[[str], None],
    ) -> None:
        self._address = address
        self._port = port
        self._senders = senders
        self._deliver = deliver
        self._refuse = refuse
        self._selector: selectors.BaseSelector | None = None
        self._udp: socket.socket | None = None
        self._tcp: socket.socket | None = None
        self._connections: dict[socket.socket, _Connection] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def udp_port(self) -> int:
        """The port in use; it differs from the TCP one only when port 0 was asked for."""
        assert self._udp is not None
        return int(self._udp.getsockname()[1])

    @property
    def tcp_port(self) -> int:
        """The TCP port in use."""
        assert self._tcp is not None
        return int(self._tcp.getsockname()[1])

    def start(self) -> None:
        """Open both sockets, or raise ``OSError`` and open none, then start the thread."""
        try:
            self._udp = self._open(socket.SOCK_DGRAM)
            self._tcp = self._open(socket.SOCK_STREAM)
            self._tcp.listen(MAX_CONNECTIONS)
        except OSError:
            self._close()
            raise
        self._selector = selectors.DefaultSelector()
        self._selector.register(self._udp, selectors.EVENT_READ)
        self._selector.register(self._tcp, selectors.EVENT_READ)
        self._thread = threading.Thread(target=self._run, name="aurafarm-syslog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """End the thread and close every socket."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        self._close()

    def _open(self, kind: socket.SocketKind) -> socket.socket:
        family = socket.AF_INET6 if ":" in self._address else socket.AF_INET
        opened = socket.socket(family, kind)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                # Without it a second program on Windows could take the port over.
                opened.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif kind == socket.SOCK_STREAM:
                opened.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                # ``[::]`` takes IPv4 senders too.
                opened.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            with suppress(OSError):
                opened.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _SOCKET_BUFFER)
            opened.bind((self._address, self._port))
            opened.setblocking(False)
        except OSError:
            opened.close()
            raise
        return opened

    def _close(self) -> None:
        for opened in (self._udp, self._tcp, *self._connections):
            if opened is not None:
                opened.close()
        self._connections.clear()
        if self._selector is not None:
            self._selector.close()
            self._selector = None

    def _run(self) -> None:
        assert self._selector is not None
        line_seconds = SLICE_SECONDS / READS_PER_SLICE
        paid_until = 0.0
        while not self._stop.is_set():
            ready = [key.fileobj for key, _ in self._selector.select(_WAIT_SECONDS)]
            cost = self._read_round(ready)  # type: ignore[arg-type]
            now = time.monotonic()
            # Counted over all rounds: many small ones must not add up to more than the limit.
            paid_until = max(paid_until, now - SLICE_SECONDS) + cost * line_seconds
            if paid_until >= now:
                self._stop.wait(paid_until - now + SLICE_SECONDS)

    def _read_round(self, ready: list[socket.socket]) -> int:
        """Read a little from each side and return how many lines that cost.

        Datagrams come first, and TCP stops at its share, so neither can starve the other.
        """
        cost = 0
        streams = [item for item in ready if item in self._connections]
        # The one that waited longest comes first, because the round may end before the last.
        streams.sort(key=lambda item: self._connections[item].read_at)
        if self._udp in ready:
            cost += self._guarded(self._read_datagrams, self._udp)
        if self._tcp in ready:
            cost += self._guarded(self._accept, self._tcp)
        spent = 0
        for stream in streams:
            if spent >= READS_PER_SLICE:
                break
            spent += self._guarded(self._read_stream, stream)
        return cost + spent

    def _guarded(self, read: Callable[[socket.socket], int], ready: socket.socket) -> int:
        try:
            return read(ready)
        except Exception:  # one broken sender must not end the thread
            logger.warning("reading syslog failed", exc_info=True)
            return READS_PER_SLICE

    def _read_datagrams(self, udp: socket.socket) -> int:
        for count in range(READS_PER_SLICE):
            try:
                data, peer = udp.recvfrom(_DATAGRAM)
            except BlockingIOError:
                return count
            except OSError:
                continue  # Windows reports old network errors here.
            if self._senders.may_send(peer[0]):
                self._deliver("syslog-udp", peer[0], data[:MAX_LINE], len(data) > MAX_LINE)
            else:
                self._refuse(peer[0])
        return READS_PER_SLICE

    def _accept(self, tcp: socket.socket) -> int:
        try:
            opened, peer = tcp.accept()
        except OSError:
            return 1
        if not self._senders.may_send(peer[0]):
            opened.close()
            self._refuse(peer[0])
            return 1
        opened.setblocking(False)
        with suppress(OSError):
            opened.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if len(self._connections) >= MAX_CONNECTIONS:
            self._drop(min(self._connections, key=lambda item: self._connections[item].last))
        assert self._selector is not None
        self._selector.register(opened, selectors.EVENT_READ)
        self._connections[opened] = _Connection(peer[0])
        return 1

    def _read_stream(self, opened: socket.socket) -> int:
        connection = self._connections.get(opened)
        if connection is None:
            return 0  # Dropped for a newer one in this same round.
        connection.read_at = time.monotonic()
        try:
            data = opened.recv(_TCP_READ)
        except BlockingIOError:
            return 0
        except OSError:
            data = b""
        # A sender may close right after its last line, without a newline.
        lines = connection.framer.feed(data or b"\n")
        for line, cut in lines:
            if line.strip():
                self._deliver("syslog-tcp", connection.peer, line, cut)
        if data:
            connection.last = time.monotonic()
        else:
            self._drop(opened)
        return max(1, len(lines))

    def _drop(self, opened: socket.socket) -> None:
        self._connections.pop(opened, None)
        if self._selector is not None:
            with suppress(KeyError, ValueError):
                self._selector.unregister(opened)
        opened.close()
