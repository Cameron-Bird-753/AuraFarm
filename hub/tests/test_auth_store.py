"""Tests for users and sessions in the store (``docs/architecture/auth-spec.md`` section 3)."""

from __future__ import annotations

import base64
import hashlib
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path

import pytest
from aurafarm_hub.store import LastAdminError, Store, StoreError, User, UserExistsError

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)


def _hash(number: int) -> str:
    """A well-formed hash of no known password, without the cost of scrypt."""
    salt, key = (base64.b64encode(bytes([number]) * size).decode() for size in (16, 32))
    return f"scrypt$32768$8$3${salt}${key}"


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "hub.db"


@pytest.fixture
def store(path: Path) -> Iterator[Store]:
    store = Store.open(path)
    yield store
    store.close()


@pytest.fixture
def ada(store: Store) -> User:
    return store.create_user("ada", "admin", _hash(1), NOW)


def _session(store: Store, user: User, number: int = 1, now: datetime = NOW) -> str:
    token = store.create_session(user.id, _hash(number), now)
    assert token is not None
    return token


def _rows(path: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(path)) as database:
        return database.execute(sql).fetchall()


# --- migration ------------------------------------------------------------


def test_migration_from_0002_keeps_the_cases(tmp_path: Path, path: Path) -> None:
    migrations = files("aurafarm_hub.store") / "migrations"
    old = tmp_path / "old"
    old.mkdir()
    for name in ("0001_initial.sql", "0002_cases.sql"):
        shutil.copy(str(migrations / name), old / name)
    before = Store.open(path, migrations_dir=old)
    fields = {"title": "Docs down", "service": "docs", "status": "open", "symptoms": ""}
    case = before.create_case({**fields, "root_cause": "", "resolution": "", "checks": []}, NOW)
    assert before.schema_version() == 2
    before.close()

    with closing(Store.open(path)) as store:
        assert store.schema_version() == 4
        assert store.list_cases("", None, 10) == [case]
        assert store.list_users() == []
        assert not store.has_enabled_admin()


def test_the_tables_of_the_spec(store: Store, path: Path) -> None:
    def columns(table: str) -> list[str]:
        return [row[1] for row in _rows(path, f"PRAGMA table_info({table})")]

    assert columns("users") == [
        "id",
        "username",
        "role",
        "disabled",
        "created_at",
        "updated_at",
    ]
    assert columns("credentials") == ["user_id", "kind", "secret", "updated_at"]
    assert columns("sessions") == [
        "token_hash",
        "user_id",
        "method",
        "created_at",
        "last_seen_at",
        "expires_at",
    ]
    assert _rows(path, "SELECT name FROM sqlite_master WHERE name = 'sessions_user'")
    with closing(sqlite3.connect(path)) as database, pytest.raises(sqlite3.IntegrityError):
        database.execute("INSERT INTO users VALUES (1, 'bob', 'owner', 0, '', '')")


def test_deleting_a_user_row_deletes_what_hangs_on_it(store: Store, path: Path, ada: User) -> None:
    _session(store, ada)
    with closing(sqlite3.connect(path)) as database, database:
        database.execute("PRAGMA foreign_keys = ON")
        database.execute("DELETE FROM users")

    assert _rows(path, "SELECT * FROM credentials") == []
    assert _rows(path, "SELECT * FROM sessions") == []


# --- users ----------------------------------------------------------------


def test_create_list_and_find(store: Store, ada: User) -> None:
    bob = store.create_user("Bob.B-1_x", "viewer", _hash(2), NOW)

    assert (bob.username, bob.role, bob.disabled, bob.created_at) == (
        "bob.b-1_x",
        "viewer",
        False,
        NOW,
    )
    assert store.list_users() == [ada, bob]
    assert store.find_user("BOB.b-1_X") == (bob, _hash(2))
    assert store.find_user("carol") is None
    assert store.find_user("not a name") is None
    assert store.find_user("\ud800") is None
    assert store.has_enabled_admin()


@pytest.mark.parametrize("name", ["", "a", "a" * 33, ".ada", "-ada", "ad a", "ada\n", "ädä", "a/b"])
def test_bad_names_are_refused(store: Store, name: str) -> None:
    with pytest.raises(ValueError, match="a name needs"):
        store.create_user(name, "viewer", _hash(1), NOW)
    assert store.list_users() == []


def test_a_taken_name_a_bad_role_and_a_plain_password_are_refused(store: Store, ada: User) -> None:
    with pytest.raises(UserExistsError):
        store.create_user("ADA", "viewer", _hash(2), NOW)
    with pytest.raises(ValueError, match="role"):
        store.create_user("bob", "owner", _hash(2), NOW)
    with pytest.raises(ValueError, match="role"):
        store.update_user(ada.id, NOW, role="owner")
    with pytest.raises(ValueError, match="not a password hash") as error:
        store.create_user("bob", "viewer", "plain password text", NOW)
    assert "plain" not in str(error.value)
    with pytest.raises(ValueError):
        store.update_user(ada.id, NOW, password_hash="plain password text")
    with pytest.raises(ValueError):
        store.change_own_password(ada.id, _hash(1), "plain password text", "t", NOW)

    assert store.list_users() == [ada]
    assert store.find_user("ada") == (ada, _hash(1))


def test_update_changes_only_what_is_given(store: Store, ada: User) -> None:
    store.create_user("bob", "admin", _hash(2), NOW)
    later = NOW + DAY

    changed = store.update_user(ada.id, later, role="viewer")

    assert changed is not None
    assert (changed.role, changed.disabled, changed.updated_at) == ("viewer", False, later)
    assert changed.created_at == NOW
    assert store.find_user("ada") == (changed, _hash(1))
    disabled = store.update_user(ada.id, later, disabled=True, password_hash=_hash(3))
    assert disabled is not None and disabled.disabled and disabled.role == "viewer"
    assert store.find_user("ada") == (disabled, _hash(3))
    assert store.update_user(99, later, role="viewer") is None


# --- the last admin -------------------------------------------------------


@pytest.mark.parametrize("change", [{"role": "viewer"}, {"disabled": True}])
def test_the_last_enabled_admin_stays(store: Store, ada: User, change: dict) -> None:
    bob = store.create_user("bob", "admin", _hash(2), NOW)
    store.create_user("eve", "viewer", _hash(3), NOW)
    assert store.update_user(bob.id, NOW, disabled=True) is not None
    token = _session(store, ada)

    with pytest.raises(LastAdminError):
        store.update_user(ada.id, NOW, password_hash=_hash(4), **change)

    assert store.find_user("ada") == (ada, _hash(1))
    assert store.session_user(token, NOW) == ada
    # A viewer, and an admin who is already disabled, can still be changed.
    assert store.update_user(bob.id, NOW, role="viewer") is not None


def test_two_processes_cannot_both_remove_an_admin(path: Path, store: Store, ada: User) -> None:
    bob = store.create_user("bob", "admin", _hash(2), NOW)
    start = threading.Barrier(2)
    results: list[str] = []

    def demote(connection: Store, user: User) -> None:
        start.wait()
        try:
            connection.update_user(user.id, NOW, role="viewer")
            results.append("changed")
        except LastAdminError:
            results.append("refused")

    with closing(Store.open(path)) as other:
        threads = [
            threading.Thread(target=demote, args=pair) for pair in ((store, ada), (other, bob))
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert sorted(results) == ["changed", "refused"]
    assert store.has_enabled_admin()


def test_the_admin_check_holds_the_write_lock(path: Path, store: Store, ada: User) -> None:
    statements: list[str] = []
    store._connection.set_trace_callback(statements.append)

    with pytest.raises(LastAdminError):
        store.update_user(ada.id, NOW, disabled=True)

    assert statements[0] == "BEGIN IMMEDIATE"
    assert statements[-1] == "ROLLBACK"


def test_a_locked_database_is_a_store_error(path: Path, store: Store, ada: User) -> None:
    store._connection.execute("PRAGMA busy_timeout = 1")
    token = _session(store, ada)
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(StoreError):
            store.update_user(ada.id, NOW, disabled=True)
        # Reading a session does not need the write lock, even when it wants to touch it.
        assert store.session_user(token, NOW + DAY) == ada
        other.execute("ROLLBACK")
    assert store.create_user("bob", "viewer", _hash(2), NOW).username == "bob"


# --- sessions -------------------------------------------------------------


def test_only_the_hash_of_a_token_is_stored(store: Store, path: Path, ada: User) -> None:
    token = _session(store, ada)

    assert len(token) >= 43
    ((stored, method, created, seen, expires),) = _rows(
        path, "SELECT token_hash, method, created_at, last_seen_at, expires_at FROM sessions"
    )
    assert stored == hashlib.sha256(token.encode()).hexdigest()
    assert method == "password"
    assert datetime.fromisoformat(created) == datetime.fromisoformat(seen) == NOW
    assert datetime.fromisoformat(expires) == NOW + 30 * DAY
    assert store.session_user(token, NOW) == ada
    assert store.session_user(stored, NOW) is None
    assert store.session_user("", NOW) is None
    assert token != _session(store, ada)


def test_making_a_session_checks_again(store: Store, ada: User) -> None:
    store.create_user("bob", "admin", _hash(2), NOW)

    assert store.create_session(ada.id, _hash(9), NOW) is None
    assert store.create_session(99, _hash(1), NOW) is None
    store.update_user(ada.id, NOW, disabled=True)
    assert store.create_session(ada.id, _hash(1), NOW) is None


def test_the_idle_limit(store: Store, ada: User) -> None:
    token = _session(store, ada)

    assert store.session_user(token, NOW + 7 * DAY) is None
    assert store.session_user(token, NOW + 7 * DAY - MINUTE) == ada
    assert store.session_user(token, NOW + 13 * DAY) == ada


def test_an_automatic_read_does_not_move_the_idle_limit(store: Store, ada: User) -> None:
    token = _session(store, ada)
    for day in range(1, 7):
        assert store.session_user(token, NOW + day * DAY, touch=False) == ada

    assert store.session_user(token, NOW + 7 * DAY, touch=False) is None


def test_the_absolute_limit(store: Store, ada: User) -> None:
    token = _session(store, ada)
    for day in range(1, 30):
        assert store.session_user(token, NOW + day * DAY) == ada

    assert store.session_user(token, NOW + 30 * DAY - MINUTE) == ada
    assert store.session_user(token, NOW + 30 * DAY) is None


def test_last_seen_is_written_at_most_every_five_minutes(
    store: Store, path: Path, ada: User
) -> None:
    token = _session(store, ada)

    def seen(moment: datetime) -> datetime:
        assert store.session_user(token, moment) == ada
        return datetime.fromisoformat(_rows(path, "SELECT last_seen_at FROM sessions")[0][0])

    assert seen(NOW + 5 * MINUTE - timedelta(seconds=1)) == NOW
    assert seen(NOW + 5 * MINUTE) == NOW + 5 * MINUTE
    assert seen(NOW + 9 * MINUTE) == NOW + 5 * MINUTE


def test_a_login_deletes_expired_sessions_and_the_replaced_one(
    store: Store, path: Path, ada: User
) -> None:
    _session(store, ada)
    fresh = _session(store, ada, now=NOW + 6 * DAY)
    replaced = _session(store, ada, now=NOW + 6 * DAY)

    token = store.create_session(ada.id, _hash(1), NOW + 8 * DAY, replaces=replaced)

    assert token is not None
    assert _rows(path, "SELECT COUNT(*) FROM sessions") == [(2,)]
    assert store.session_user(fresh, NOW + 8 * DAY) == ada
    assert store.session_user(replaced, NOW + 8 * DAY) is None


def test_ending_a_session(store: Store, ada: User) -> None:
    token, other = _session(store, ada), _session(store, ada)

    assert store.end_session(token) == ada
    assert store.end_session(token) is None
    assert store.session_user(token, NOW) is None
    assert store.session_user(other, NOW) == ada


@pytest.mark.parametrize(
    "change", [{"role": "viewer"}, {"disabled": True}, {"password_hash": _hash(5)}]
)
def test_a_change_ends_the_users_sessions_only(store: Store, ada: User, change: dict) -> None:
    bob = store.create_user("bob", "admin", _hash(2), NOW)
    mine, his = _session(store, ada), _session(store, bob, 2)

    store.update_user(ada.id, NOW, **change)

    assert store.session_user(mine, NOW) is None
    assert store.session_user(his, NOW) == bob
    # Enabling again does not bring a session back.
    store.update_user(ada.id, NOW, disabled=False)
    assert store.session_user(mine, NOW) is None


def test_a_change_to_the_same_role_ends_nothing(store: Store, ada: User) -> None:
    token = _session(store, ada)

    store.update_user(ada.id, NOW, role="admin", disabled=False)

    assert store.session_user(token, NOW) is not None


def test_a_failed_change_keeps_password_and_sessions(store: Store, path: Path, ada: User) -> None:
    token = _session(store, ada)
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(
            "CREATE TRIGGER stop BEFORE DELETE ON sessions BEGIN SELECT RAISE(ABORT, 'no'); END"
        )

    with pytest.raises(StoreError):
        store.update_user(ada.id, NOW, password_hash=_hash(5))

    assert store.find_user("ada") == (ada, _hash(1))
    assert store.session_user(token, NOW) == ada


def test_the_kept_session(store: Store, ada: User) -> None:
    store.create_user("bob", "admin", _hash(2), NOW)
    token, other = _session(store, ada), _session(store, ada)

    store.update_user(ada.id, NOW, password_hash=_hash(5), keep_token=token)
    assert store.session_user(token, NOW) is not None
    assert store.session_user(other, NOW) is None

    store.update_user(ada.id, NOW, password_hash=_hash(6), role="viewer", keep_token=token)
    assert store.session_user(token, NOW) is None


def test_changing_ones_own_password(store: Store, ada: User) -> None:
    store.create_user("bob", "admin", _hash(2), NOW)
    token, other = _session(store, ada), _session(store, ada)

    assert not store.change_own_password(ada.id, _hash(9), _hash(5), token, NOW)
    assert store.session_user(other, NOW) == ada

    assert store.change_own_password(ada.id, _hash(1), _hash(5), token, NOW)
    assert store.session_user(token, NOW) is not None
    assert store.session_user(other, NOW) is None
    found = store.find_user("ada")
    assert found is not None and found[1] == _hash(5)

    store.update_user(ada.id, NOW, disabled=True)
    assert not store.change_own_password(ada.id, _hash(5), _hash(6), token, NOW)
