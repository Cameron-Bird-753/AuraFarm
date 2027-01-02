"""Tests for the SQLite store and its versioned migrations."""

from __future__ import annotations

import os
import sqlite3
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from aurafarm_hub.store import Store, StoreError
from aurafarm_hub.store.store import make_private
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus


def _health(
    *,
    status: HealthStatus = HealthStatus.UP,
    reason: ErrorCode | None = None,
    detail: str | None = None,
    checked_at: datetime | None = None,
) -> Health:
    return Health(
        status=status,
        reason=reason,
        detail=detail,
        checked_at=checked_at if checked_at is not None else datetime.now(UTC),
    )


def _query(db_path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(db_path)) as connection:
        return connection.execute(sql, params).fetchall()


def _table_columns(db_path: Path, table: str) -> list[str]:
    rows = _query(db_path, "SELECT name FROM pragma_table_info(?)", (table,))
    return [str(row[0]) for row in rows]


def _write_migrations(folder: Path, files: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, sql in files.items():
        (folder / name).write_text(sql, encoding="utf-8")
    return folder


def test_memory_store_has_the_latest_schema_version() -> None:
    store = Store.open(":memory:")
    try:
        assert store.schema_version() == 4
    finally:
        store.close()


def test_initial_migration_creates_the_spec_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "hub.db"
    store = Store.open(db_path)
    store.close()

    assert _table_columns(db_path, "health_latest") == [
        "instance",
        "status",
        "reason",
        "detail",
        "checked_at",
    ]
    assert _table_columns(db_path, "health_events") == [
        "id",
        "instance",
        "status",
        "reason",
        "detail",
        "checked_at",
    ]
    assert _table_columns(db_path, "entities") == [
        "id",
        "instance",
        "kind",
        "name",
        "attributes",
        "first_seen",
        "last_seen",
    ]
    index = _query(
        db_path,
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name = ?",
        ("health_events_instance",),
    )
    assert index == [("health_events_instance",)]


def test_reopening_applies_nothing_new(tmp_path: Path) -> None:
    db_path = tmp_path / "hub.db"
    Store.open(db_path).close()

    store = Store.open(db_path)
    try:
        assert store.schema_version() == 4
    finally:
        store.close()

    assert _query(db_path, "SELECT version FROM schema_migrations") == [(1,), (2,), (3,), (4,)]
    assert _query(db_path, "SELECT name FROM schema_migrations") == [
        ("0001_initial.sql",),
        ("0002_cases.sql",),
        ("0003_auth.sql",),
        ("0004_logs.sql",),
    ]


def test_open_creates_a_missing_parent_folder(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "deeper" / "hub.db"
    assert not db_path.parent.exists()

    store = Store.open(db_path)
    try:
        assert db_path.parent.is_dir()
        assert db_path.exists()
        assert store.schema_version() == 4
    finally:
        store.close()


def test_bad_migration_name_raises_store_error_naming_the_file(
    tmp_path: Path,
) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations", {"1_initial.sql": "CREATE TABLE widgets (id INTEGER);"}
    )

    with pytest.raises(StoreError, match="1_initial.sql"):
        Store.open(tmp_path / "hub.db", migrations_dir=migrations)


def test_migrations_are_applied_in_number_order(tmp_path: Path) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations",
        {
            "0001_initial.sql": "CREATE TABLE widgets (id INTEGER PRIMARY KEY);",
            "0002_add_label.sql": "ALTER TABLE widgets ADD COLUMN label TEXT;",
        },
    )
    db_path = tmp_path / "hub.db"

    store = Store.open(db_path, migrations_dir=migrations)
    try:
        assert store.schema_version() == 2
    finally:
        store.close()

    assert _table_columns(db_path, "widgets") == ["id", "label"]
    assert _query(db_path, "SELECT version FROM schema_migrations ORDER BY version") == [
        (1,),
        (2,),
    ]


def test_failed_migration_rolls_back_and_names_the_file(tmp_path: Path) -> None:
    migrations = _write_migrations(
        tmp_path / "migrations",
        {
            "0001_initial.sql": (
                "CREATE TABLE good (id INTEGER);\nINSERT INTO missing_table VALUES (1);\n"
            )
        },
    )
    db_path = tmp_path / "hub.db"

    with pytest.raises(StoreError, match="0001_initial.sql"):
        Store.open(db_path, migrations_dir=migrations)

    # The table created inside the failed transaction is gone and no version
    # was recorded; only the store-owned bookkeeping table remains.
    assert (
        _query(
            db_path,
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("good",),
        )
        == []
    )
    assert _query(db_path, "SELECT COUNT(*) FROM schema_migrations") == [(0,)]


def test_connections_that_open_a_new_database_together_all_succeed(tmp_path: Path) -> None:
    def open_it(path: Path) -> int:
        start.wait()
        with closing(Store.open(path)) as store:
            return store.schema_version()

    for number in range(10):
        path = tmp_path / f"hub-{number}.db"
        start = threading.Barrier(6)
        with ThreadPoolExecutor(6) as pool:
            assert list(pool.map(open_it, [path] * 6)) == [4] * 6
        assert _query(path, "SELECT version FROM schema_migrations") == [(1,), (2,), (3,), (4,)]


@pytest.mark.skipif(os.name != "posix", reason="file modes exist on POSIX only")
def test_only_the_owner_can_read_the_database(tmp_path: Path) -> None:
    def modes(path: Path) -> set[int]:
        found = [Path(f"{path}{end}") for end in ("", "-wal", "-shm")]
        return {stat.S_IMODE(name.stat().st_mode) for name in found}

    new = tmp_path / "new.db"
    with closing(Store.open(new)):
        assert modes(new) == {0o600}

        for end in ("", "-wal", "-shm"):
            Path(f"{new}{end}").chmod(0o644)
        with closing(Store.open(new)) as again:
            assert modes(new) == {0o600}
            assert again.schema_version() == 4


def test_protecting_a_database_keeps_its_content(tmp_path: Path) -> None:
    path = tmp_path / "hub.db"
    make_private(path)
    assert path.read_bytes() == b""
    with closing(Store.open(path)) as store:
        make_private(path)
        assert store.schema_version() == 4


def test_closed_store_refuses_queries() -> None:
    store = Store.open(":memory:")
    store.close()

    assert store.closed is True
    with pytest.raises(StoreError, match="closed"):
        store.schema_version()
    store.close()


# --- health history -------------------------------------------------------


def test_record_health_inserts_the_first_event_and_latest() -> None:
    store = Store.open(":memory:")
    try:
        health = _health()
        store.record_health("demo:pve1", health)

        events = store.health_history("demo:pve1", 10)
        assert len(events) == 1
        assert events[0].status is HealthStatus.UP
        assert events[0].checked_at == health.checked_at
        assert store.latest_health("demo:pve1") == health
    finally:
        store.close()


def test_same_status_and_reason_updates_latest_only() -> None:
    store = Store.open(":memory:")
    try:
        first = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        second = first + timedelta(seconds=5)
        store.record_health("demo:pve1", _health(detail="one", checked_at=first))
        store.record_health("demo:pve1", _health(detail="two", checked_at=second))

        events = store.health_history("demo:pve1", 10)
        assert len(events) == 1
        assert events[0].checked_at == first
        latest = store.latest_health("demo:pve1")
        assert latest is not None
        assert latest.checked_at == second
        assert latest.detail == "two"
    finally:
        store.close()


def test_status_or_reason_change_inserts_an_event() -> None:
    store = Store.open(":memory:")
    try:
        base = datetime(2026, 1, 1, tzinfo=UTC)
        store.record_health("demo:pve1", _health(checked_at=base))
        store.record_health(
            "demo:pve1",
            _health(
                status=HealthStatus.DOWN,
                reason=ErrorCode.UNREACHABLE,
                checked_at=base + timedelta(seconds=1),
            ),
        )
        store.record_health(
            "demo:pve1",
            _health(
                status=HealthStatus.DOWN,
                reason=ErrorCode.TIMEOUT,
                checked_at=base + timedelta(seconds=2),
            ),
        )
        store.record_health("demo:pve1", _health(checked_at=base + timedelta(seconds=3)))

        events = store.health_history("demo:pve1", 10)
        assert [event.status for event in events] == [
            HealthStatus.UP,
            HealthStatus.DOWN,
            HealthStatus.DOWN,
            HealthStatus.UP,
        ]
        assert [event.reason for event in events] == [
            None,
            ErrorCode.TIMEOUT,
            ErrorCode.UNREACHABLE,
            None,
        ]
    finally:
        store.close()


def test_five_hundred_and_first_event_drops_the_oldest() -> None:
    store = Store.open(":memory:")
    try:
        base = datetime(2026, 1, 1, tzinfo=UTC)
        store.record_health("demo:pve1", _health(checked_at=base))
        for index in range(1, 501):
            status = HealthStatus.DOWN if index % 2 else HealthStatus.UP
            reason = ErrorCode.UNREACHABLE if status is HealthStatus.DOWN else None
            store.record_health(
                "demo:pve1",
                _health(
                    status=status,
                    reason=reason,
                    checked_at=base + timedelta(seconds=index),
                ),
            )

        events = store.health_history("demo:pve1", 1000)
        assert len(events) == 500
        assert events[0].checked_at == base + timedelta(seconds=500)
        assert events[-1].checked_at == base + timedelta(seconds=1)
    finally:
        store.close()


def test_health_history_is_empty_without_events() -> None:
    store = Store.open(":memory:")
    try:
        assert store.health_history("demo:ghost", 10) == []
        assert store.latest_health("demo:ghost") is None
    finally:
        store.close()


# --- entities -------------------------------------------------------------


def test_save_entities_keeps_first_seen_and_updates_last_seen(tmp_path: Path) -> None:
    db_path = tmp_path / "hub.db"
    first = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    second = first + timedelta(minutes=5)
    entity = Entity(
        id="demo:pve1:vm/101",
        kind="vm",
        name="dns-1",
        attributes={"memory_mb": 2048, "cores": 2},
    )
    store = Store.open(db_path)
    try:
        store.save_entities("demo:pve1", [entity], first)
        store.save_entities("demo:pve1", [entity.model_copy(update={"name": "dns-2"})], second)

        rows = _query(
            db_path,
            "SELECT id, instance, kind, name, attributes, first_seen, last_seen FROM entities",
        )
        assert rows == [
            (
                "demo:pve1:vm/101",
                "demo:pve1",
                "vm",
                "dns-2",
                '{"cores": 2, "memory_mb": 2048}',
                first.isoformat(),
                second.isoformat(),
            )
        ]
    finally:
        store.close()
