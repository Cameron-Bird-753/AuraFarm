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

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus
from pydantic import BaseModel, ConfigDict

from aurafarm_hub.auth.passwords import is_hash
from aurafarm_hub.store.auth import (
    ABSOLUTE_LIMIT,
    IDLE_LIMIT,
    TOUCH_EVERY,
    USER_SELECT,
    User,
    check_role,
    normalize_username,
    timestamp,
    token_hash,
    user_from_row,
)
from aurafarm_hub.store.cases import COLUMNS, SELECT, Case, case_from_row, like_pattern
from aurafarm_hub.store.logs import LogStore

#: Accepted migration file names: four digits, underscore, lower-case name.
MIGRATION_NAME_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")

#: Most health events kept per instance; older events are dropped after an insert.
HISTORY_LIMIT = 500

#: How long opening waits for another process (also sqlite3's own default).
LOCK_SECONDS = 5.0

_MEMORY_PATH = ":memory:"


class StoreError(RuntimeError):
    """The store could not be opened, migrated or queried."""


class UserExistsError(StoreError):
    """The user name is taken."""


class LastAdminError(StoreError):
    """The change would leave no enabled admin."""


class HealthEvent(BaseModel):
    """One recorded change of an instance's health."""

    model_config = ConfigDict(extra="forbid")

    status: HealthStatus
    reason: ErrorCode | None = None
    detail: str | None = None
    checked_at: datetime


def make_private(path: Path) -> None:
    """Create ``path`` if needed and let only its owner read it and its side files.

    It holds password hashes. SQLite gives a new ``-wal`` and ``-shm`` the mode of the
    database file. An existing file is never opened here: closing it would drop the locks
    SQLite holds on it in this process.
    """
    real = path.resolve()
    try:
        os.close(os.open(real, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        pass
    for name in (real, Path(f"{real}-wal"), Path(f"{real}-shm")):
        if name.is_file():
            try:
                name.chmod(0o600)
            except FileNotFoundError:
                pass  # Another process closed the database just now.


def _use_wal(connection: sqlite3.Connection) -> None:
    """Switch to WAL, trying again while another process does the same.

    SQLite reports this one lock at once instead of waiting its busy timeout.
    """
    deadline = time.monotonic() + LOCK_SECONDS
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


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
            if os.name == "posix":
                try:
                    make_private(file_path)
                except OSError as exc:
                    raise StoreError(f"cannot protect database {target!r}: {exc}") from exc

        try:
            connection = sqlite3.connect(target, isolation_level=None, check_same_thread=False)
            connection.execute("PRAGMA foreign_keys = ON")
            if journal_mode is not None:
                _use_wal(connection)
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

    def open_logs(self) -> LogStore:
        """The log lines of this database; the caller closes it before the store.

        A database in memory cannot be opened twice, so there it shares this connection.
        """
        if self._path != _MEMORY_PATH:
            return LogStore.open(self._path)
        return LogStore(
            self._connection,
            self._connection,
            write_lock=self._lock,
            read_lock=self._lock,
            owned=False,
        )

    def schema_version(self) -> int:
        """Return the highest applied migration version (``0`` if none)."""
        with self._lock:
            self._ensure_open()
            return self._stored_version()

    def latest_health(self, instance_key: str) -> Health | None:
        """Return the most recently recorded health of ``instance_key``, if any."""
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                "SELECT status, reason, detail, checked_at FROM health_latest WHERE instance = ?",
                (instance_key,),
            ).fetchone()
        if row is None:
            return None
        return _health_from_row(row)

    def health_history(self, instance_key: str, limit: int) -> list[HealthEvent]:
        """Return the newest ``limit`` events of ``instance_key``, newest first."""
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(
                "SELECT status, reason, detail, checked_at FROM health_events "
                "WHERE instance = ? ORDER BY id DESC LIMIT ?",
                (instance_key, limit),
            ).fetchall()
        return [_event_from_row(row) for row in rows]

    def record_health(self, instance_key: str, health: Health) -> bool:
        """Upsert the latest health and append an event when status or reason changed.

        The first check of an instance always appends an event. After an append
        the instance keeps at most :data:`HISTORY_LIMIT` events (oldest dropped).
        Returns whether an event was appended.
        """
        status = health.status.value
        reason = health.reason.value if health.reason is not None else None
        checked_at = health.checked_at.isoformat()
        with self._lock:
            self._ensure_open()
            try:
                self._connection.execute("BEGIN")
                self._connection.execute(
                    "INSERT INTO health_latest (instance, status, reason, detail, checked_at) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(instance) DO UPDATE SET "
                    "status = excluded.status, reason = excluded.reason, "
                    "detail = excluded.detail, checked_at = excluded.checked_at",
                    (instance_key, status, reason, health.detail, checked_at),
                )
                changed = self._event_changed(instance_key, status, reason)
                if changed:
                    self._connection.execute(
                        "INSERT INTO health_events "
                        "(instance, status, reason, detail, checked_at) VALUES (?, ?, ?, ?, ?)",
                        (instance_key, status, reason, health.detail, checked_at),
                    )
                    self._trim_events(instance_key)
                self._connection.execute("COMMIT")
            except sqlite3.Error as exc:
                self._connection.execute("ROLLBACK")
                raise StoreError(f"cannot record health for {instance_key!r}: {exc}") from exc
        return changed

    def save_entities(
        self, instance_key: str, entities: Sequence[Entity], seen_at: datetime
    ) -> None:
        """Upsert discovered ``entities`` for ``instance_key`` at ``seen_at``.

        The first time an entity id is stored its ``first_seen`` is kept; later
        saves only update the other columns and ``last_seen``. Attributes are
        stored as JSON text with sorted keys.
        """
        seen = seen_at.isoformat()
        with self._lock:
            self._ensure_open()
            try:
                self._connection.execute("BEGIN")
                for entity in entities:
                    self._connection.execute(
                        "INSERT INTO entities "
                        "(id, instance, kind, name, attributes, first_seen, last_seen) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(id) DO UPDATE SET "
                        "instance = excluded.instance, kind = excluded.kind, "
                        "name = excluded.name, attributes = excluded.attributes, "
                        "last_seen = excluded.last_seen",
                        (
                            entity.id,
                            instance_key,
                            entity.kind,
                            entity.name,
                            json.dumps(entity.attributes, sort_keys=True),
                            seen,
                            seen,
                        ),
                    )
                self._connection.execute("COMMIT")
            except sqlite3.Error as exc:
                self._connection.execute("ROLLBACK")
                raise StoreError(f"cannot save entities for {instance_key!r}: {exc}") from exc

    def list_cases(self, text: str, status: str | None, limit: int) -> list[Case]:
        """Return up to ``limit`` cases, newest first, filtered by ``text`` and ``status``."""
        where: list[str] = []
        values: list[object] = []
        if text:
            fields = ("title", "service_id", "symptoms", "root_cause", "resolution")
            where.append("(" + " OR ".join(f"{name} LIKE ? ESCAPE '\\'" for name in fields) + ")")
            values.extend([like_pattern(text)] * len(fields))
        if status is not None:
            where.append("status = ?")
            values.append(status)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(
                f"{SELECT}{clause} ORDER BY id DESC LIMIT ?", (*values, limit)
            ).fetchall()
        return [case_from_row(row) for row in rows]

    def get_case(self, case_id: int) -> Case | None:
        """Return one case, or ``None``."""
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(f"{SELECT} WHERE id = ?", (case_id,)).fetchone()
        return None if row is None else case_from_row(row)

    def create_case(self, fields: Mapping[str, object], now: datetime) -> Case:
        """Insert a case with every editable field and return it."""
        values = _case_columns(fields)
        values["opened_at"] = now.isoformat()
        values["resolved_at"] = now.isoformat() if values["status"] == "resolved" else None
        names = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self._lock:
            self._ensure_open()
            cursor = self._connection.execute(
                f"INSERT INTO cases ({names}) VALUES ({marks})", tuple(values.values())
            )
            row = self._connection.execute(f"{SELECT} WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return case_from_row(row)

    def update_case(
        self, case_id: int, changes: Mapping[str, object], now: datetime
    ) -> Case | None:
        """Change ``changes`` on one case and return it, or ``None`` when unknown."""
        values = _case_columns(changes)
        sets = [f"{name} = ?" for name in values]
        params = list(values.values())
        if values.get("status") == "open":
            sets.append("resolved_at = NULL")
        elif values.get("status") == "resolved":
            sets.append("resolved_at = COALESCE(resolved_at, ?)")
            params.append(now.isoformat())
        with self._lock:
            self._ensure_open()
            if sets:
                self._connection.execute(
                    f"UPDATE cases SET {', '.join(sets)} WHERE id = ?", (*params, case_id)
                )
            row = self._connection.execute(f"{SELECT} WHERE id = ?", (case_id,)).fetchone()
        return None if row is None else case_from_row(row)

    def create_user(self, username: str, role: str, password_hash: str, now: datetime) -> User:
        """Add an enabled user; a taken name raises :class:`UserExistsError`."""
        name = normalize_username(username)
        check_role(role)
        _check_hash(password_hash)
        stamp = timestamp(now)
        with self._transaction() as connection:
            if connection.execute("SELECT 1 FROM users WHERE username = ?", (name,)).fetchone():
                raise UserExistsError("that name is taken")
            user_id = connection.execute(
                "INSERT INTO users (username, role, disabled, created_at, updated_at) "
                "VALUES (?, ?, 0, ?, ?)",
                (name, role, stamp, stamp),
            ).lastrowid
            connection.execute(
                "INSERT INTO credentials (user_id, kind, secret, updated_at) "
                "VALUES (?, 'password', ?, ?)",
                (user_id, password_hash, stamp),
            )
            row = connection.execute(f"{USER_SELECT} WHERE id = ?", (user_id,)).fetchone()
        return user_from_row(row)

    def list_users(self) -> list[User]:
        """Return every user, by name."""
        with self._lock:
            self._ensure_open()
            rows = self._connection.execute(f"{USER_SELECT} ORDER BY username").fetchall()
        return [user_from_row(row) for row in rows]

    def find_user(self, username: str) -> tuple[User, str] | None:
        """Return a user and the password hash, or ``None``; a badly formed name is unknown."""
        try:
            name = normalize_username(username)
        except ValueError:
            return None
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(f"{USER_SELECT} WHERE username = ?", (name,)).fetchone()
            if row is None:
                return None
            user = user_from_row(row)
            stored = self._password_hash(user.id)
        return user, stored or ""

    def has_enabled_admin(self) -> bool:
        """Whether anyone can manage the hub."""
        with self._lock:
            self._ensure_open()
            return self._enabled_admins() > 0

    def update_user(
        self,
        user_id: int,
        now: datetime,
        *,
        role: str | None = None,
        disabled: bool | None = None,
        password_hash: str | None = None,
        keep_token: str | None = None,
    ) -> User | None:
        """Change what is given and return the user, or ``None`` when unknown.

        A new password, another role or disabling ends the user's sessions in the same
        transaction. ``keep_token`` names the session that survives when only the password
        changes: the one of a user changing their own. Losing the last enabled admin raises
        :class:`LastAdminError` and changes nothing.
        """
        if role is not None:
            check_role(role)
        if password_hash is not None:
            _check_hash(password_hash)
        with self._transaction() as connection:
            row = connection.execute(f"{USER_SELECT} WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                return None
            before = user_from_row(row)
            connection.execute(
                "UPDATE users SET role = ?, disabled = ?, updated_at = ? WHERE id = ?",
                (
                    before.role if role is None else role,
                    int(before.disabled if disabled is None else disabled),
                    timestamp(now),
                    user_id,
                ),
            )
            row = connection.execute(f"{USER_SELECT} WHERE id = ?", (user_id,)).fetchone()
            after = user_from_row(row)
            if before.role == "admin" and not before.disabled and self._enabled_admins() == 0:
                raise LastAdminError("the last admin must stay")
            if password_hash is not None:
                self._set_password(user_id, password_hash, now)
            if after.role != before.role or after.disabled:
                self._end_sessions(user_id)
            elif password_hash is not None:
                self._end_sessions(user_id, keep_token)
        return after

    def change_own_password(
        self, user_id: int, verified_hash: str, new_hash: str, token: str, now: datetime
    ) -> bool:
        """Set a new password and end the user's sessions other than ``token``.

        False, and nothing changed, when the user was disabled or the password changed
        since ``verified_hash`` was checked.
        """
        _check_hash(new_hash)
        with self._transaction() as connection:
            if not self._still_valid(user_id, verified_hash):
                return False
            self._set_password(user_id, new_hash, now)
            connection.execute(
                "UPDATE users SET updated_at = ? WHERE id = ?", (timestamp(now), user_id)
            )
            self._end_sessions(user_id, token)
        return True

    def create_session(
        self, user_id: int, verified_hash: str, now: datetime, *, replaces: str | None = None
    ) -> str | None:
        """Make a session after a password check and return its token, which is not stored.

        ``None`` when the user was disabled or the password changed since ``verified_hash``
        was checked. Expired sessions and the one of token ``replaces`` are deleted.
        """
        token = secrets.token_urlsafe(32)
        with self._transaction() as connection:
            if not self._still_valid(user_id, verified_hash):
                return None
            connection.execute(
                "DELETE FROM sessions WHERE expires_at <= ? OR last_seen_at <= ?",
                (timestamp(now), timestamp(now - IDLE_LIMIT)),
            )
            if replaces is not None:
                connection.execute(
                    "DELETE FROM sessions WHERE token_hash = ?", (token_hash(replaces),)
                )
            connection.execute(
                "INSERT INTO sessions "
                "(token_hash, user_id, method, created_at, last_seen_at, expires_at) "
                "VALUES (?, ?, 'password', ?, ?, ?)",
                (
                    token_hash(token),
                    user_id,
                    timestamp(now),
                    timestamp(now),
                    timestamp(now + ABSOLUTE_LIMIT),
                ),
            )
        return token

    def session_user(self, token: str, now: datetime, *, touch: bool = True) -> User | None:
        """Return the enabled user of a live session, or ``None``.

        ``touch=False`` does not count as use: the idle limit goes on.
        """
        key = token_hash(token)
        with self._lock:
            self._ensure_open()
            row = self._connection.execute(
                "SELECT user_id, last_seen_at FROM sessions "
                "WHERE token_hash = ? AND expires_at > ? AND last_seen_at > ?",
                (key, timestamp(now), timestamp(now - IDLE_LIMIT)),
            ).fetchone()
            if row is None:
                return None
            user_id, last_seen_at = row
            row = self._connection.execute(
                f"{USER_SELECT} WHERE id = ? AND disabled = 0", (user_id,)
            ).fetchone()
            if row is None:
                return None
            if touch and now - datetime.fromisoformat(last_seen_at) >= TOUCH_EVERY:
                try:
                    self._connection.execute(
                        "UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?",
                        (timestamp(now), key),
                    )
                except sqlite3.OperationalError:
                    pass  # Another process holds the database: the next request writes it.
        return user_from_row(row)

    def end_session(self, token: str) -> User | None:
        """Delete a session and return whose it was, or ``None`` when there was none."""
        key = token_hash(token)
        with self._transaction() as connection:
            row = connection.execute(
                f"{USER_SELECT} JOIN sessions ON sessions.user_id = users.id "
                "WHERE sessions.token_hash = ?",
                (key,),
            ).fetchone()
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (key,))
        return None if row is None else user_from_row(row)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """Hold the lock and one write transaction; any exception rolls it back.

        ``BEGIN IMMEDIATE`` takes SQLite's write lock before the first read, because the
        user command can run beside the hub.
        """
        with self._lock:
            self._ensure_open()
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                yield self._connection
                self._connection.execute("COMMIT")
            except BaseException as exc:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                if isinstance(exc, sqlite3.Error):
                    raise StoreError(f"cannot change the users or sessions: {exc}") from exc
                raise

    def _enabled_admins(self) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin' AND disabled = 0"
        ).fetchone()
        return int(row[0])

    def _password_hash(self, user_id: int) -> str | None:
        row = self._connection.execute(
            "SELECT secret FROM credentials WHERE user_id = ? AND kind = 'password'", (user_id,)
        ).fetchone()
        return None if row is None else str(row[0])

    def _still_valid(self, user_id: int, verified_hash: str) -> bool:
        """Whether the user is enabled and the password is still the verified one."""
        enabled = self._connection.execute(
            "SELECT 1 FROM users WHERE id = ? AND disabled = 0", (user_id,)
        ).fetchone()
        return enabled is not None and self._password_hash(user_id) == verified_hash

    def _set_password(self, user_id: int, password_hash: str, now: datetime) -> None:
        self._connection.execute(
            "INSERT INTO credentials (user_id, kind, secret, updated_at) "
            "VALUES (?, 'password', ?, ?) ON CONFLICT(user_id, kind) DO UPDATE SET "
            "secret = excluded.secret, updated_at = excluded.updated_at",
            (user_id, password_hash, timestamp(now)),
        )

    def _end_sessions(self, user_id: int, keep_token: str | None = None) -> None:
        keep = "" if keep_token is None else token_hash(keep_token)
        self._connection.execute(
            "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, keep)
        )

    def _event_changed(self, instance_key: str, status: str, reason: str | None) -> bool:
        """Whether ``status``/``reason`` differ from the instance's newest event."""
        row = self._connection.execute(
            "SELECT status, reason FROM health_events WHERE instance = ? ORDER BY id DESC LIMIT 1",
            (instance_key,),
        ).fetchone()
        if row is None:
            return True
        return row[0] != status or row[1] != reason

    def _trim_events(self, instance_key: str) -> None:
        """Drop the oldest events beyond :data:`HISTORY_LIMIT` for ``instance_key``."""
        self._connection.execute(
            "DELETE FROM health_events WHERE instance = ? AND id NOT IN "
            "(SELECT id FROM health_events WHERE instance = ? ORDER BY id DESC LIMIT ?)",
            (instance_key, instance_key, HISTORY_LIMIT),
        )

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
            try:
                # Another process may be opening the database too: take the write lock, then
                # look again whether it was faster.
                self._connection.execute("BEGIN IMMEDIATE")
                if self._stored_version() >= version:
                    self._connection.execute("ROLLBACK")
                    continue
                for statement in statements:
                    self._connection.execute(statement)
                self._connection.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, datetime.now(UTC).isoformat()),
                )
                self._connection.execute("COMMIT")
            except sqlite3.Error as exc:
                if self._connection.in_transaction:
                    self._connection.execute("ROLLBACK")
                raise StoreError(f"migration {name!r} failed: {exc}") from exc


def _check_hash(password_hash: str) -> None:
    """Refuse anything but a hash, so a plain password can never be stored."""
    if not is_hash(password_hash):
        raise ValueError("not a password hash")


def _case_columns(fields: Mapping[str, object]) -> dict[str, object]:
    """Map API field names to column values; unknown names raise ``KeyError``."""
    return {
        COLUMNS[name]: json.dumps(value) if name == "checks" else value
        for name, value in fields.items()
    }


def _event_from_row(row: tuple[object, ...]) -> HealthEvent:
    """Build a :class:`HealthEvent` from a ``(status, reason, detail, checked_at)`` row."""
    status, reason, detail, checked_at = row
    return HealthEvent(
        status=HealthStatus(str(status)),
        reason=ErrorCode(str(reason)) if reason is not None else None,
        detail=str(detail) if detail is not None else None,
        checked_at=datetime.fromisoformat(str(checked_at)),
    )


def _health_from_row(row: tuple[object, ...]) -> Health:
    """Build a :class:`Health` from a ``(status, reason, detail, checked_at)`` row."""
    event = _event_from_row(row)
    return Health(
        status=event.status,
        reason=event.reason,
        detail=event.detail,
        checked_at=event.checked_at,
    )
