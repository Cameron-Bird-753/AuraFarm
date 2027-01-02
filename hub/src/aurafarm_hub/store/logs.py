"""Log lines in SQLite, on database connections of their own.

Writing a batch or searching everything must never hold the lock of
:class:`aurafarm_hub.store.Store`, which the session check of every request needs. See
``docs/architecture/logs-spec.md`` sections 6 and 7.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import astuple, dataclass, fields

from aurafarm_hub.store.cases import like_pattern

#: Most lines deleted in one transaction.
TRIM_ROWS = 500
#: Seconds a search may take, and may wait for the one before it.
SEARCH_SECONDS = 3.0
#: Largest number of groups that is returned.
MAX_GROUPS = 50

#: SQLite instructions between two looks at the clock.
_STEPS = 50_000


class LogStoreError(RuntimeError):
    """The database refused a batch of lines or a search."""


class SearchTimeout(LogStoreError):
    """A search took longer than :data:`SEARCH_SECONDS`."""


@dataclass(frozen=True, slots=True)
class LogLine:
    """One line to store; ``severity`` counts from 0 (critical) to 4 (debug)."""

    received_ms: int
    claimed_at: str | None
    source: str
    sender: str | None
    claimed_host: str | None
    host: str | None
    service: str | None
    app: str | None
    severity: int
    text: str
    pattern: int


@dataclass(frozen=True, slots=True)
class LogFilter:
    """What to look for; ``None`` and ``""`` mean everything."""

    since_ms: int | None = None
    until_ms: int | None = None
    service: str | None = None
    host: str | None = None
    severity: int | None = None
    text: str = ""

    def where(self) -> tuple[list[str], list[object]]:
        """The conditions, with ``?`` for every value, and the values."""
        parts: list[str] = []
        values: list[object] = []
        for condition, value in (
            ("received_ms >= ?", self.since_ms),
            ("received_ms < ?", self.until_ms),
            ("service = ?", self.service),
            ("severity <= ?", self.severity),
        ):
            if value is not None:
                parts.append(condition)
                values.append(value)
        if self.host is not None:
            parts.append("(host = ? OR sender = ?)")
            values += [self.host, self.host]
        if self.text:
            parts.append("(text LIKE ? ESCAPE '\\' OR app LIKE ? ESCAPE '\\')")
            values += [like_pattern(self.text)] * 2
        return parts, values


@dataclass(frozen=True, slots=True)
class LogGroup:
    """Similar lines: how many, since when, and the newest of them."""

    count: int
    first_ms: int
    newest: LogLine


_COLUMNS = ", ".join(field.name for field in fields(LogLine))
_INSERT = f"INSERT INTO logs ({_COLUMNS}) VALUES ({', '.join('?' for _ in fields(LogLine))})"
_OLDEST = "DELETE FROM logs WHERE id IN (SELECT id FROM logs {} ORDER BY received_ms, id LIMIT ?)"


def _clause(parts: Sequence[str]) -> str:
    return f" WHERE {' AND '.join(parts)}" if parts else ""


class LogStore:
    """The ``logs`` table, with one connection that writes and one that searches."""

    def __init__(
        self,
        writer: sqlite3.Connection,
        reader: sqlite3.Connection,
        *,
        write_lock: threading.Lock,
        read_lock: threading.Lock,
        owned: bool,
    ) -> None:
        self._writer = writer
        self._reader = reader
        self._write_lock = write_lock
        self._read_lock = read_lock
        self._owned = owned
        self._rows = int(writer.execute("SELECT COUNT(*) FROM logs").fetchone()[0])

    @classmethod
    def open(cls, path: str) -> LogStore:
        """Open two connections to a database file that has its migrations."""
        connections: list[sqlite3.Connection] = []
        try:
            for _ in range(2):
                connections.append(
                    sqlite3.connect(path, isolation_level=None, check_same_thread=False)
                )
            writer, reader = connections
            # Safe with WAL: a power cut can lose the last lines, never break the file.
            writer.execute("PRAGMA synchronous = NORMAL")
            reader.execute("PRAGMA query_only = ON")
            return cls(
                writer, reader, write_lock=threading.Lock(), read_lock=threading.Lock(), owned=True
            )
        except sqlite3.Error as exc:
            for connection in connections:
                connection.close()
            raise LogStoreError(f"cannot open the log table: {exc}") from exc

    def close(self) -> None:
        """Close the connections, after the calls that are still running."""
        if self._owned:
            with self._write_lock, self._read_lock:
                self._writer.close()
                self._reader.close()

    @property
    def rows(self) -> int:
        """How many lines are kept."""
        return self._rows

    @contextmanager
    def _writing(self) -> Iterator[sqlite3.Connection]:
        with self._write_lock:
            try:
                self._writer.execute("BEGIN IMMEDIATE")
                yield self._writer
                self._writer.execute("COMMIT")
            except BaseException as exc:
                # A closed connection has no transaction, and asking it raises.
                try:
                    if self._writer.in_transaction:
                        self._writer.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                if isinstance(exc, sqlite3.Error):
                    raise LogStoreError(f"cannot write log lines: {exc}") from exc
                raise

    def add(self, lines: Sequence[LogLine], *, oldest_ms: int, max_rows: int) -> bool:
        """Store ``lines`` and delete some that are too old or too many.

        One call deletes at most :data:`TRIM_ROWS` of each kind, so it stays short. Returns
        whether there may be more to delete.
        """
        with self._writing() as connection:
            connection.executemany(_INSERT, [astuple(line) for line in lines])
            deleted = connection.execute(
                _OLDEST.format("WHERE received_ms < ?"), (oldest_ms, TRIM_ROWS)
            ).rowcount
            more = deleted == TRIM_ROWS
            surplus = self._rows + len(lines) - deleted - max_rows
            if surplus > 0:
                limit = min(surplus, TRIM_ROWS)
                deleted += connection.execute(_OLDEST.format(""), (limit,)).rowcount
                more = more or surplus > TRIM_ROWS
        self._rows += len(lines) - deleted
        return more

    def delete_source(self, source: str) -> None:
        """Delete every line of ``source``."""
        with self._writing() as connection:
            deleted = connection.execute("DELETE FROM logs WHERE source = ?", (source,)).rowcount
        self._rows -= deleted

    @contextmanager
    def _searching(self) -> Iterator[sqlite3.Connection]:
        if not self._read_lock.acquire(timeout=SEARCH_SECONDS):
            raise SearchTimeout("another search is still running")
        deadline = time.monotonic() + SEARCH_SECONDS
        try:
            self._reader.set_progress_handler(lambda: time.monotonic() > deadline, _STEPS)
            yield self._reader
        except sqlite3.Error as exc:
            if time.monotonic() > deadline:
                raise SearchTimeout("the search was stopped") from exc
            raise LogStoreError(f"cannot search the log lines: {exc}") from exc
        finally:
            try:
                self._reader.set_progress_handler(None, 0)
            except sqlite3.Error:
                pass  # Closed meanwhile.
            self._read_lock.release()

    def search(
        self, wanted: LogFilter, limit: int, before: tuple[int, int] | None = None
    ) -> list[tuple[int, LogLine]]:
        """Up to ``limit`` lines with their ids, newest first, older than ``before``."""
        parts, values = wanted.where()
        if before is not None:
            parts.append("(received_ms, id) < (?, ?)")
            values += before
        with self._searching() as connection:
            rows = connection.execute(
                f"SELECT id, {_COLUMNS} FROM logs{_clause(parts)} "
                "ORDER BY received_ms DESC, id DESC LIMIT ?",
                (*values, limit),
            ).fetchall()
        return [(row[0], LogLine(*row[1:])) for row in rows]

    def groups(self, wanted: LogFilter, limit: int = MAX_GROUPS) -> list[LogGroup]:
        """The largest groups of similar lines, largest first.

        With a single ``MAX()`` SQLite takes the other columns from that row: the newest line.
        """
        parts, values = wanted.where()
        with self._searching() as connection:
            rows = connection.execute(
                f"SELECT COUNT(*) AS number, MAX(id) AS newest, {_COLUMNS} FROM logs"
                f"{_clause(parts)} GROUP BY pattern ORDER BY number DESC, newest DESC LIMIT ?",
                (*values, limit),
            ).fetchall()
            found = []
            for count, _, *columns in rows:
                line = LogLine(*columns)
                first = connection.execute(
                    "SELECT MIN(received_ms) FROM logs WHERE pattern = ?", (line.pattern,)
                ).fetchone()[0]
                # The oldest one may have been deleted between the two questions.
                found.append(LogGroup(count, line.received_ms if first is None else first, line))
        return found

    def oldest_ms(self) -> int | None:
        """When the oldest line that is kept arrived."""
        with self._searching() as connection:
            row = connection.execute("SELECT MIN(received_ms) FROM logs").fetchone()
        return None if row[0] is None else int(row[0])
