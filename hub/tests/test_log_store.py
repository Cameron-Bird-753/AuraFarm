"""The ``logs`` table: search, paging, groups, limits and its own connections."""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from importlib.resources import files
from pathlib import Path

import aurafarm_hub.store.logs as logs_module
import pytest
from aurafarm_hub.logs.pattern import pattern_key
from aurafarm_hub.store import Store
from aurafarm_hub.store.logs import (
    TRIM_ROWS,
    LogFilter,
    LogLine,
    LogStore,
    LogStoreError,
    SearchTimeout,
)


@pytest.fixture(params=["memory", "file"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[LogStore]:
    path = ":memory:" if request.param == "memory" else tmp_path / "hub.db"
    with closing(Store.open(path)) as main, closing(main.open_logs()) as logs:
        yield logs


def _line(received_ms: int, text: str = "hello", **values: object) -> LogLine:
    defaults: dict[str, object] = {
        "claimed_at": None,
        "source": "syslog-udp",
        "sender": "10.0.0.1",
        "claimed_host": None,
        "host": None,
        "service": None,
        "app": None,
        "severity": 3,
    }
    app = values.get("app")
    return LogLine(
        received_ms=received_ms,
        text=text,
        pattern=pattern_key(app if isinstance(app, str) else None, text),
        **{**defaults, **values},  # type: ignore[arg-type]
    )


def _add(store: LogStore, *lines: LogLine, oldest_ms: int = 0, max_rows: int = 10_000) -> bool:
    return store.add(lines, oldest_ms=oldest_ms, max_rows=max_rows)


def _texts(store: LogStore, **wanted: object) -> list[str]:
    return [line.text for _, line in store.search(LogFilter(**wanted), 100)]  # type: ignore[arg-type]


def test_an_older_database_gets_the_table(tmp_path: Path) -> None:
    migrations = files("aurafarm_hub.store") / "migrations"
    old = tmp_path / "old"
    old.mkdir()
    for name in ("0001_initial.sql", "0002_cases.sql", "0003_auth.sql"):
        shutil.copy(str(migrations / name), old / name)
    path = tmp_path / "hub.db"
    Store.open(path, migrations_dir=old).close()

    with closing(Store.open(path)) as main, closing(main.open_logs()) as logs:
        assert main.schema_version() == 4
        assert logs.rows == 0


def test_a_line_comes_back_as_it_was_stored(store: LogStore) -> None:
    line = _line(
        5, "x", claimed_at="t", claimed_host="c", host="h", service="s", app="a", severity=0
    )
    _add(store, line)

    assert store.search(LogFilter(), 10) == [(1, line)]


def test_newest_first_and_every_line_once_over_pages(store: LogStore) -> None:
    # Many lines share a millisecond, and a clock can go backwards.
    times = [5, 5, 5, 9, 1, 5, 9]
    _add(store, *(_line(at, str(index)) for index, at in enumerate(times)))

    seen: list[str] = []
    before = None
    while page := store.search(LogFilter(), 2, before):
        seen += [line.text for _, line in page]
        before = (page[-1][1].received_ms, page[-1][0])

    assert seen == ["6", "3", "5", "2", "1", "0", "4"]


def test_filters(store: LogStore) -> None:
    _add(
        store,
        _line(1, "one", service="dns", host="pve1", severity=1),
        _line(2, "two", service="docs", host="pve2", severity=2, app="Wiki"),
        _line(3, "three", sender="10.0.0.9", severity=4),
    )

    assert _texts(store, service="dns") == ["one"]
    assert _texts(store, host="pve2") == ["two"]
    assert _texts(store, host="10.0.0.9") == ["three"]
    assert _texts(store, severity=2) == ["two", "one"]
    assert _texts(store, since_ms=2) == ["three", "two"]
    assert _texts(store, until_ms=2) == ["one"]
    assert _texts(store, text="WIKI") == ["two"]
    assert _texts(store, text="T", severity=3) == ["two"]


@pytest.mark.parametrize("text", ["%", "_", "\\", "'", '" OR 1=1 --'])
def test_the_search_text_is_literal(store: LogStore, text: str) -> None:
    _add(store, _line(1, "plain"), _line(2, f"with {text} inside"))

    assert _texts(store, text=text) == [f"with {text} inside"]
    assert _texts(store, service=text) == []


def test_groups_count_similar_lines(store: LogStore) -> None:
    _add(
        store,
        _line(1, "took 5 ms"),
        _line(2, "disk failed", severity=1),
        _line(3, "took 7 ms"),
        _line(9, "took 9 ms", host="pve1"),
    )

    groups = store.groups(LogFilter())

    assert [(g.count, g.first_ms, g.newest.text) for g in groups] == [
        (3, 1, "took 9 ms"),
        (1, 2, "disk failed"),
    ]
    assert groups[0].newest.host == "pve1"
    # "First seen" looks at every line that is kept, the count only at the wanted ones.
    later = store.groups(LogFilter(since_ms=3))
    assert [(g.count, g.first_ms) for g in later] == [(2, 1)]
    assert len(store.groups(LogFilter(), 1)) == 1


def test_old_and_surplus_lines_are_deleted(store: LogStore) -> None:
    _add(store, *(_line(at, str(at)) for at in range(10)))

    assert _add(store, _line(20, "new"), oldest_ms=4) is False
    assert _texts(store) == ["new", "9", "8", "7", "6", "5", "4"]
    _add(store, _line(21, "newer"), max_rows=3)
    assert _texts(store) == ["newer", "new", "9"]
    assert store.rows == 3


def test_deleting_is_done_in_steps(store: LogStore) -> None:
    _add(store, *(_line(at) for at in range(TRIM_ROWS * 2 + 50)))

    assert _add(store, max_rows=50) is True
    assert store.rows == TRIM_ROWS + 50
    assert _add(store, max_rows=50) is False
    assert store.rows == 50
    assert _add(store, oldest_ms=10**9) is False
    assert store.rows == 0


def test_one_source_can_be_deleted(store: LogStore) -> None:
    _add(store, _line(1, "a", source="demo"), _line(2, "b"))

    store.delete_source("demo")

    assert _texts(store) == ["b"]
    assert store.rows == 1


def test_a_slow_search_is_stopped(store: LogStore, monkeypatch: pytest.MonkeyPatch) -> None:
    _add(store, *(_line(at, "x" * 200) for at in range(3000)), max_rows=10_000)
    monkeypatch.setattr(logs_module, "SEARCH_SECONDS", 0.0)
    monkeypatch.setattr(logs_module, "_STEPS", 100)

    with pytest.raises(SearchTimeout):
        store.search(LogFilter(text="nothing like it"), 10)

    monkeypatch.setattr(logs_module, "SEARCH_SECONDS", 3.0)
    assert len(store.search(LogFilter(), 10)) == 10


def test_writing_and_searching_do_not_hold_the_main_store(tmp_path: Path) -> None:
    with closing(Store.open(tmp_path / "hub.db")) as main, closing(main.open_logs()) as logs:
        with logs._writing(), logs._searching():
            # A session check reads like this; with a shared lock it would hang here.
            assert main._lock.acquire(timeout=0)
            main._lock.release()
            assert main.list_users() == []


def test_a_locked_database_refuses_a_batch_and_keeps_the_count(tmp_path: Path) -> None:
    path = tmp_path / "hub.db"
    with closing(Store.open(path)) as main, closing(main.open_logs()) as logs:
        logs._writer.execute("PRAGMA busy_timeout = 10")
        with closing(sqlite3.connect(path, isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            with pytest.raises(LogStoreError):
                _add(logs, _line(1))
            assert logs.rows == 0
            other.execute("ROLLBACK")
        _add(logs, _line(1))
        assert logs.rows == 1


def test_a_closed_store_raises_its_own_error(tmp_path: Path) -> None:
    with closing(Store.open(tmp_path / "hub.db")) as main:
        logs = main.open_logs()
        logs.close()
        with pytest.raises(LogStoreError):
            logs.search(LogFilter(), 1)
        with pytest.raises(LogStoreError):
            _add(logs, _line(1))
