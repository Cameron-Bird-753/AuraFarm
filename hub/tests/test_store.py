"""Tests for the SQLite store and its versioned migrations."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from aurafarm_hub.store import Store, StoreError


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


def test_memory_store_has_schema_version_one() -> None:
    store = Store.open(":memory:")
    try:
        assert store.schema_version() == 1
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
        assert store.schema_version() == 1
    finally:
        store.close()

    assert _query(db_path, "SELECT version FROM schema_migrations") == [(1,)]
    assert _query(db_path, "SELECT name FROM schema_migrations") == [("0001_initial.sql",)]


def test_open_creates_a_missing_parent_folder(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "deeper" / "hub.db"
    assert not db_path.parent.exists()

    store = Store.open(db_path)
    try:
        assert db_path.parent.is_dir()
        assert db_path.exists()
        assert store.schema_version() == 1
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


def test_closed_store_refuses_queries() -> None:
    store = Store.open(":memory:")
    store.close()

    assert store.closed is True
    with pytest.raises(StoreError, match="closed"):
        store.schema_version()
    store.close()
