"""The log feed in a running hub: collector, the hub's own events, settings and the API."""

from __future__ import annotations

import socket
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aurafarm_hub.logs.collector as collector_module
import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.inventory import Inventory
from aurafarm_hub.logs.collector import Collector, HubEvent, from_ms, to_ms
from aurafarm_hub.logs.senders import Senders
from aurafarm_hub.store import Store
from aurafarm_hub.store.logs import LogFilter, LogStore, LogStoreError, SearchTimeout
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus
from fastapi.testclient import TestClient
from pydantic import ValidationError

HERE = "127.0.0.1"


def _wait(done: Callable[[], bool]) -> None:
    limit = time.monotonic() + 5
    while not done():
        assert time.monotonic() < limit
        time.sleep(0.01)


@pytest.fixture
def logs(tmp_path: Path) -> Iterator[LogStore]:
    with closing(Store.open(tmp_path / "hub.db")) as store, closing(store.open_logs()) as logs:
        yield logs


def _collector(logs: LogStore, **limits: int) -> Collector:
    def redact(text: str) -> str:
        return text.replace("s3same", "[redacted]")

    return Collector(
        logs, Senders(Inventory()), redact, **{"max_days": 14, "max_rows": 1000, **limits}
    )


def _texts(logs: LogStore) -> list[str]:
    return [line.text for _, line in logs.search(LogFilter(), 200)]


# --- collector -------------------------------------------------------------


def test_lines_are_cleaned_before_they_are_stored(logs: LogStore) -> None:
    collector = _collector(logs)
    collector.deliver(
        "syslog-udp", "::ffff:10.0.0.1", b"<11>Jan  1 10:00:00 nas s3same[1]: a\x07 token=x1", False
    )
    collector.event(HubEvent(datetime.now(UTC), "error", "s3same is down"))

    collector.flush()

    (_, line), (_, event) = logs.search(LogFilter(), 10)
    if line.source == "hub":
        line, event = event, line
    assert (line.sender, line.claimed_host, line.app) == ("10.0.0.1", "nas", "[redacted]")
    assert (line.text, line.severity) == ("a token=[redacted]", 1)
    assert (event.text, event.severity, event.sender) == ("[redacted] is down", 1, None)


def test_a_full_queue_drops_new_lines_but_no_event(
    logs: LogStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collector_module, "MAX_WAITING", 150)
    collector = _collector(logs)
    for number in range(200):
        collector.deliver("syslog-udp", "10.0.0.1", b"line %d" % number, False)
    collector.event(HubEvent(datetime.now(UTC), "info", "still heard"))

    collector.write_batch()

    assert collector.counts.received == 200
    assert collector.counts.queue_full == 50
    # One batch at a time, events first.
    assert collector.counts.stored == collector_module.BATCH
    assert "still heard" in _texts(logs)
    assert collector.waiting == 51


def test_a_refused_batch_is_counted_and_the_next_one_goes_on(
    logs: LogStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> bool:
        raise LogStoreError("disk full")

    collector = _collector(logs)
    collector.deliver("syslog-udp", "10.0.0.1", b"lost", False)
    with monkeypatch.context() as patch:
        patch.setattr(logs, "add", refuse)
        collector.flush()
    collector.deliver("syslog-udp", "10.0.0.1", b"kept", False)
    collector.flush()

    assert (collector.counts.write_failed, collector.counts.stored) == (1, 1)
    assert _texts(logs) == ["kept"]


def test_kept_lines_are_limited_by_age_and_number(logs: LogStore) -> None:
    collector = _collector(logs, max_days=2, max_rows=5)
    now = datetime.now(UTC)
    for days in (5, 1):
        collector.event(HubEvent(now - timedelta(days=days), "info", f"{days} days old"))
    collector.flush()
    assert _texts(logs) == ["1 days old"]

    for number in range(8):
        collector.event(HubEvent(now, "info", f"line {number}"))
    collector.flush()
    assert _texts(logs) == [f"line {number}" for number in (7, 6, 5, 4, 3)]


def test_milliseconds_and_back() -> None:
    moment = datetime(2027, 1, 1, 12, 0, 0, 123000, tzinfo=UTC)

    assert from_ms(to_ms(moment)) == moment


# --- settings --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "listen"),
    [
        ("10.0.0.5:5514", ("10.0.0.5", 5514)),
        ("0.0.0.0:0", ("0.0.0.0", 0)),
        ("[::]:5514", ("::", 5514)),
    ],
)
def test_listen_addresses(text: str, listen: tuple[str, int]) -> None:
    assert load_settings({"AURAFARM_SYSLOG": text}).syslog_listen == listen


@pytest.mark.parametrize(
    "env",
    [
        {"AURAFARM_SYSLOG": value}
        for value in ("", "5514", "on", "localhost:5514", "10.0.0.5", "10.0.0.500:1", "::1:5514")
    ]
    + [
        {"AURAFARM_SYSLOG": "10.0.0.5:70000"},
        {"AURAFARM_SYSLOG_ALLOW": "everybody"},
        {"AURAFARM_LOG_DAYS": "0"},
        {"AURAFARM_LOG_ROWS": "5"},
    ],
)
def test_bad_settings_stop_the_hub(env: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        load_settings(env)


# --- the running hub -------------------------------------------------------


def _client(tmp_path: Path, **settings: object) -> TestClient:
    values = {"data_dir": tmp_path, "poll_seconds": 0, "auth": "off", **settings}
    return TestClient(create_app(Settings(**values)), base_url="http://127.0.0.1")


def _get(client: TestClient, path: str) -> dict:
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_receiver_is_off_by_default(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        status = _get(client, "/api/logs/status")

        assert client.app.state.logs.receiver is None
    assert status["receiver"] == {"state": "off", "listen": None, "error": None}
    assert {"id": "dns", "name": "DNS"} in status["services"]
    assert {"id": "pve1", "name": "pve1"} in status["hosts"]


def test_a_datagram_reaches_the_page(tmp_path: Path) -> None:
    with _client(tmp_path, syslog=f"{HERE}:0", syslog_allow=HERE) as client:
        port = client.app.state.logs.receiver.udp_port
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"<28>Jan  1 10:00:00 pve1 dns[3]: 100% <b>full</b>", (HERE, port))
        _wait(lambda: _get(client, "/api/logs/status")["counts"]["stored"] == 1)
        found = _get(client, "/api/logs?service=dns&severity=warning&q=100%25")
        status = _get(client, "/api/logs/status")

    (line,) = found["lines"]
    assert found["next"] is None
    assert line.pop("received_at").endswith("Z")
    assert line.pop("claimed_at").endswith("-01-01T10:00:00")
    assert line.pop("id") > 0
    assert line == {
        "source": "syslog-udp",
        "sender": HERE,
        "claimed_host": "pve1",
        "host": "pve1",
        "service": "dns",
        "app": "dns",
        "severity": "warning",
        "text": "100% <b>full</b>",
    }
    assert status["receiver"]["state"] == "on"
    assert status["counts"]["received"] == 1


def test_an_address_in_use_does_not_stop_the_hub(tmp_path: Path) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            other.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        other.bind((HERE, 0))
        port = other.getsockname()[1]
        with _client(tmp_path, syslog=f"{HERE}:{port}") as client:
            receiver = _get(client, "/api/logs/status")["receiver"]
            assert client.get("/api/health").status_code == 200

    assert receiver["state"] == "failed"
    assert receiver["listen"] == f"{HERE}:{port}"
    assert "port" in receiver["error"]


def test_demo_lines_are_renewed_and_never_shown_live(tmp_path: Path) -> None:
    for _ in range(2):
        with _client(tmp_path) as client:
            lines = _get(client, "/api/logs?limit=200")["lines"]
            status = _get(client, "/api/logs/status")
        assert len(lines) == 78
        assert {line["source"] for line in lines} == {"demo"}
        assert not any("example-" in line["text"] for line in lines)
        assert any("password=[redacted]" in line["text"] for line in lines)
        assert all(line["host"] and line["service"] for line in lines)
    assert status["counts"]["stored"] == 0

    live = Settings(data_dir=tmp_path, mode="live", poll_seconds=0)
    app = create_app(live)
    with TestClient(app):
        assert app.state.logs.store.rows == 0


def test_lines_outlive_a_restart(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        client.app.state.logs.collector.event(HubEvent(datetime.now(UTC), "info", "before"))
    with _client(tmp_path) as client:
        assert [line["text"] for line in _get(client, "/api/logs?q=before")["lines"]] == ["before"]


def test_a_service_that_changes_state_writes_one_line(tmp_path: Path) -> None:
    def health(status: HealthStatus, reason: ErrorCode | None = None) -> Health:
        return Health(status=status, reason=reason, checked_at=datetime.now(UTC))

    with _client(tmp_path) as client:
        registry, collector = client.app.state.registry, client.app.state.logs.collector
        for result in (
            health(HealthStatus.UP),
            health(HealthStatus.UP),
            health(HealthStatus.DOWN, ErrorCode.TIMEOUT),
            health(HealthStatus.DOWN, ErrorCode.TIMEOUT),
        ):
            registry._record_health("demo:pve1", result)
        registry._record_health("demo:elsewhere", health(HealthStatus.DEGRADED, ErrorCode.DEGRADED))
        collector.stop()
        lines = [line for _, line in collector._store.search(LogFilter(), 200)]
        lines = [line for line in lines if line.app is None]

    # Written by a demo hub, so a live hub that gets this database deletes them.
    assert {line.source for line in lines} == {"demo"}
    found = {(line.text, line.severity, line.host, line.service) for line in lines}
    assert len(lines) == 3
    assert found == {
        ("DNS is up, checked by demo:pve1", 3, "pve1", "dns"),
        ("DNS is down: timeout, checked by demo:pve1", 1, "pve1", "dns"),
        ("demo:elsewhere is degraded", 2, None, None),
    }


async def test_a_failing_adapter_writes_a_line_when_it_changes(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path, poll_seconds=0))
    registry = app.state.registry
    heard: list[tuple[str, str, ErrorCode | None]] = []

    class Sink:
        def health_changed(self, key: str, health: Health) -> None:
            raise AssertionError

        def adapter_result(self, key: str, task: str, reason: ErrorCode | None) -> None:
            heard.append((key, task, reason))

    async def broken() -> list:
        raise RuntimeError("secret: hunter2")

    key = "demo:pve1"
    adapter = registry.instances[key]
    registry._events = Sink()
    await registry.metrics(key, refresh=True)
    await registry.discover(key)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(adapter, "metrics", broken)
        patch.setattr(adapter, "discover", broken)
        for _ in range(3):
            with pytest.raises(RuntimeError):
                await registry.metrics(key, refresh=True)
            with pytest.raises(RuntimeError):
                await registry.discover(key)
    await registry.metrics(key, refresh=True)

    assert heard == [
        (key, "metrics", ErrorCode.UNREACHABLE),
        (key, "discovery", ErrorCode.UNREACHABLE),
        (key, "metrics", None),
    ]


# --- API -------------------------------------------------------------------


def test_pages_join_without_gap_or_repeat(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        ids: list[int] = []
        path = "/api/logs?limit=30"
        while True:
            page = _get(client, path)
            ids += [line["id"] for line in page["lines"]]
            if page["next"] is None:
                break
            path = f"/api/logs?limit=30&before={page['next']}"

    assert len(ids) == len(set(ids)) == 78
    assert ids == sorted(ids, reverse=True)


def test_groups_of_similar_lines(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        body = _get(client, "/api/logs/groups?service=docs")

    assert body["more"] is False
    assert {group["service"] for group in body["groups"]} == {"docs"}
    counts = [group["count"] for group in body["groups"]]
    assert counts == sorted(counts, reverse=True)
    assert len(counts) == 3
    assert body["groups"][0]["first_at"] < body["groups"][0]["last_at"]


def test_time_filters_take_any_offset(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        newest = _get(client, "/api/logs?limit=1")["lines"][0]
        at = datetime.fromisoformat(newest["received_at"])
        local = (at + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.%f") + "%2B02:00"

        assert _get(client, f"/api/logs?since={local}")["lines"] == [newest]
        assert newest not in _get(client, f"/api/logs?until={local}")["lines"]


@pytest.mark.parametrize(
    "query",
    [
        "limit=0",
        "limit=201",
        "before=5",
        "before=5-x",
        "before=-5-1",
        "before=" + "9" * 30 + "-1",
        "severity=loud",
        "since=yesterday",
        "since=2027-01-01T00:00:00",
        "q=" + "x" * 201,
        "q=a%00",
        "service=" + "x" * 201,
    ],
)
def test_bad_queries_are_refused(tmp_path: Path, query: str) -> None:
    with _client(tmp_path) as client:
        response = client.get(f"/api/logs?{query}")

    assert response.status_code == 422


def test_a_search_that_takes_too_long_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*args: object) -> None:
        raise SearchTimeout("raw reason")

    def broken(*args: object) -> None:
        raise LogStoreError("raw reason")

    with _client(tmp_path) as client:
        monkeypatch.setattr(LogStore, "search", slow)
        first = client.get("/api/logs")
        monkeypatch.setattr(LogStore, "search", broken)
        second = client.get("/api/logs")

    assert (first.status_code, second.status_code) == (503, 503)
    assert first.json() == {"detail": "the search took too long, choose a shorter time"}
    assert second.json() == {"detail": "the database did not answer, try again"}


def test_logs_are_for_admins_only(sign_in) -> None:
    client = TestClient(create_app(Settings()), base_url="http://127.0.0.1")
    paths = ("/api/logs", "/api/logs/groups", "/api/logs/status")
    for path in paths:
        assert client.get(path).status_code in {401, 503}

    sign_in(client, "viewer")
    for path in paths:
        response = client.get(path)
        assert (response.status_code, response.json()) == (403, {"detail": "admin only"}), path
        assert response.headers["cache-control"] == "no-store"

    sign_in(client, "admin")
    for path in paths:
        # Past the guard; this client never started the feed.
        assert client.get(path).json() == {"detail": "store not open"}
