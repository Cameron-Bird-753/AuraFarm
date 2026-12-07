"""One SQLite connection with versioned SQL migrations.

The connection uses ``isolation_level=None`` (autocommit) so every migration
file can run inside one explicit ``BEGIN``/``COMMIT``. ``executescript`` is
deliberately not used: it commits any open transaction before running the
script, which would break per-migration atomicity. See
``docs/architecture/hub-store-spec.md`` section 1.

One ``sqlite3.Connection`` is kept per :class:`Store` with
``check_same_thread=False`` and guarded by a :class:`threading.Lock`, because
the synchronous API calls it from FastAPI's thread pool.
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from datetime import UTC, datetime
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

#: Accepted migration file names: four digits, underscore, lower-case name.
MIGRATION_NAME_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")

_MEMORY_PATH = ":memory:"


class StoreError(RuntimeError):
    """The store could not be opened, migrated or queried."""


def _split_statements(sql: str, *, source: str) -> list[str]:
    """Split a migration file into complete SQL statements.

    ``sqlite3.complete_statement`` marks the end of a statement, so semicolons
    inside strings or comments do not split it. Migration files keep one
    statement per block, which is what the file layout already does.
    """
    statements: list[str] = []
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        raise StoreError(f"incomplete SQL statement in migration {source!r}")
    return statements


class Store:
    """A SQLite database with its migrations applied."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        path: str,
        migrations_dir: Traversable | Path,
        lock: threading.Lock,
    ) -> None:
        self._connection = connection
        self._path = path
        self._migrations_dir = migrations_dir
        self._lock = lock
        self._closed = False

    @classmethod
    def open(
        cls,
        path: Path | str,
        *,
        migrations_dir: Path | Traversable | None = None,
    ) -> Store:
        """Open ``path`` and apply every pending migration.

        ``path`` may be ``":memory:"`` or a file path; for a file the parent
        folder is created. ``migrations_dir`` overrides the package's
        ``migrations`` folder; the tests pass a temporary folder through it to
        exercise invalid names and failures without touching the real files.
        """
        raw = os.fspath(path)
        if raw == _MEMORY_PATH:
            target = _MEMORY_PATH
            journal_mode: str | None = None
        else:
            file_path = Path(raw)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            target = str(file_path)
            journal_mode = "WAL"

        try:
            connection = sqlite3.connect(target, isolation_level=None, check_same_thread=False)
            connection.execute("PRAGMA foreign_keys = ON")
            if journal_mode is not None:
                connection.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error as exc:
            raise StoreError(f"cannot open database {target!r}: {exc}") from exc

        migrations = (
            files("aurafarm_hub.store") / "migrations" if migrations_dir is None else migrations_dir
        )
        store = cls(
            connection,
            path=target,
            migrations_dir=migrations,
            lock=threading.Lock(),
        )
        try:
            with store._lock:
                store._create_migrations_table()
                store._apply_migrations()
        except Exception:
            store._closed = True
            connection.close()
            raise
        return store

    @property
    def closed(self) -> bool:
        """Whether :meth:`close` has run."""
        with self._lock:
            return self._closed

    def close(self) -> None:
        """Close the connection; calling it again does nothing."""
        with self._lock:
            if self._closed:
                return
            self._connection.close()
            self._closed = True

    def schema_version(self) -> int:
        """Return the highest applied migration version (``0`` if none)."""
        with self._lock:
            self._ensure_open()
            return self._stored_version()

    def _ensure_open(self) -> None:
        if self._closed:
            raise StoreError("store is closed")

    def _create_migrations_table(self) -> None:
        self._connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, "
            "name TEXT NOT NULL, "
            "applied_at TEXT NOT NULL)"
        )

    def _stored_version(self) -> int:
        row = self._connection.execute(
            "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
        ).fetchone()
        return int(row[0])

    def _migration_files(self) -> list[tuple[int, str, Traversable | Path]]:
        """Return ``(version, file name, resource)`` for each migration, in order."""
        found: list[tuple[int, str, Traversable | Path]] = []
        seen: dict[int, str] = {}
        for entry in sorted(self._migrations_dir.iterdir(), key=lambda item: item.name):
            if not entry.is_file():
                continue
            match = MIGRATION_NAME_RE.fullmatch(entry.name)
            if match is None:
                raise StoreError(
                    f"invalid migration file name {entry.name!r}: expected NNNN_lower_case_name.sql"
                )
            version = int(match.group(1))
            if version in seen:
                raise StoreError(
                    f"duplicate migration version {version}: {seen[version]!r} and {entry.name!r}"
                )
            seen[version] = entry.name
            found.append((version, entry.name, entry))
        found.sort(key=lambda item: item[0])
        return found

    def _apply_migrations(self) -> None:
        current = self._stored_version()
        for version, name, entry in self._migration_files():
            if version <= current:
                continue
            try:
                sql = entry.read_text(encoding="utf-8")
            except OSError as exc:
                raise StoreError(f"cannot read migration {name!r}: {exc}") from exc
            statements = _split_statements(sql, source=name)
            self._connection.execute("BEGIN")
            try:
                for statement in statements:
                    self._connection.execute(statement)
                self._connection.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, datetime.now(UTC).isoformat()),
                )
                self._connection.execute("COMMIT")
            except sqlite3.Error as exc:
                self._connection.execute("ROLLBACK")
                raise StoreError(f"migration {name!r} failed: {exc}") from exc
