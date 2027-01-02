"""Tests for the cases store and API."""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from importlib.resources import files
from pathlib import Path

import pytest
from aurafarm_hub.app import create_app
from aurafarm_hub.config import load_settings
from aurafarm_hub.store import Store
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    env = {"AURAFARM_DATA": str(tmp_path), "AURAFARM_POLL_SECONDS": "0", "AURAFARM_AUTH": "off"}
    with TestClient(
        create_app(load_settings(env=env)), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        yield client


def _create(client: TestClient, **fields: object) -> dict:
    response = client.post("/api/cases", json={"title": "Docs down", "service": "docs", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_read_and_list_newest_first(client: TestClient) -> None:
    first = _create(client, checks=["http docs: fail"])
    second = _create(client, title="Media stutters", service="media")

    assert first["status"] == "open"
    assert first["resolved_at"] is None
    assert first["checks"] == ["http docs: fail"]
    assert client.get(f"/api/cases/{first['id']}").json() == first
    assert [case["id"] for case in client.get("/api/cases").json()] == [second["id"], first["id"]]
    assert len(client.get("/api/cases?limit=1").json()) == 1


def test_search_is_literal_and_status_filters(client: TestClient) -> None:
    _create(client, symptoms="100% CPU")
    _create(client, title="Other", root_cause="100 percent", status="resolved")

    def titles(query: str) -> list[str]:
        return [case["title"] for case in client.get(f"/api/cases?{query}").json()]

    assert titles("q=100%25") == ["Docs down"]
    assert titles("q=_") == []
    assert titles("q=PERCENT") == ["Other"]
    assert titles("status=open") == ["Docs down"]
    assert titles("status=resolved&q=100") == ["Other"]


def test_resolve_and_reopen(client: TestClient) -> None:
    case = _create(client)
    url = f"/api/cases/{case['id']}"

    resolved = client.patch(url, json={"status": "resolved", "resolution": "Restarted"}).json()
    again = client.patch(url, json={"status": "resolved"}).json()
    reopened = client.patch(url, json={"status": "open"}).json()

    assert resolved["resolved_at"] is not None
    assert resolved["resolution"] == "Restarted"
    assert again["resolved_at"] == resolved["resolved_at"]
    assert reopened["resolved_at"] is None
    assert reopened["title"] == "Docs down"
    assert client.patch(url, json={}).json() == reopened


@pytest.mark.parametrize(
    "body",
    [
        {"title": " ", "service": "docs"},
        {"title": "x" * 201, "service": "docs"},
        {"title": "x", "service": "nope"},
        {"title": "x", "service": "docs", "symptoms": "y" * 4001},
        {"title": "x", "service": "docs", "checks": ["c"] * 51},
        {"title": "x", "service": "docs", "checks": ["c" * 1001]},
        {"title": "x", "service": "docs", "status": "done"},
        {"title": "x", "service": "docs", "id": 9},
    ],
)
def test_bad_new_cases_are_refused(client: TestClient, body: dict) -> None:
    assert client.post("/api/cases", json=body).status_code == 422
    assert client.get("/api/cases").json() == []


def test_bad_edits_unknown_ids_and_no_delete(client: TestClient) -> None:
    case = _create(client)
    url = f"/api/cases/{case['id']}"

    assert client.patch(url, json={"title": None}).status_code == 422
    assert client.patch(url, json={"service": "nope"}).status_code == 422
    assert client.patch("/api/cases/999", json={"title": "y"}).status_code == 404
    assert client.get("/api/cases/999").status_code == 404
    assert client.get(f"/api/cases/{2**64}").status_code == 422
    delete = client.delete(url, headers={"Content-Type": "application/json"})
    assert delete.status_code == 405
    assert client.get(url).json() == case


def test_a_cross_site_write_is_refused(client: TestClient) -> None:
    response = client.post(
        "/api/cases",
        json={"title": "x", "service": "docs"},
        headers={"Origin": "http://evil.example"},
    )

    assert response.status_code == 403


def test_migrates_an_existing_version_one_database(tmp_path: Path) -> None:
    migrations = files("aurafarm_hub.store") / "migrations"
    old = tmp_path / "old"
    old.mkdir()
    shutil.copy(str(migrations / "0001_initial.sql"), old / "0001_initial.sql")
    path = tmp_path / "hub.db"
    Store.open(path, migrations_dir=old).close()
    with closing(sqlite3.connect(path)) as database, database:
        database.execute(
            "INSERT INTO health_latest VALUES ('demo:a', 'up', NULL, NULL, '2026-01-01T00:00:00')"
        )

    store = Store.open(path)
    try:
        assert store.schema_version() == 4
        assert store.list_cases("", None, 10) == []
        assert store.latest_health("demo:a") is not None
    finally:
        store.close()


@pytest.mark.parametrize(
    "body",
    [
        r'{"title":"\ud800","service":"docs"}',
        r'{"title":"x","service":"docs","checks":["\udfff"]}',
        r'{"title":"x","service":"docs","\ud800":1}',
    ],
)
def test_lone_surrogates_are_refused(client: TestClient, body: str) -> None:
    response = client.post("/api/cases", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 422


def test_a_refusal_does_not_echo_the_input(client: TestClient) -> None:
    body = {"title": "x", "service": "docs", "symptoms": "private-note" * 500}

    response = client.post("/api/cases", json=body)

    assert response.status_code == 422
    assert "private-note" not in response.text


def test_edits_and_queries_have_limits_too(client: TestClient) -> None:
    case = _create(client, status="resolved", resolution="rebooted")
    url = f"/api/cases/{case['id']}"

    assert case["resolved_at"] is not None
    assert client.patch(url, json={"resolution": "y" * 4001}).status_code == 422
    assert client.patch(url, json={"checks": ["c"] * 51}).status_code == 422
    for query in ("limit=0", "limit=201", "status=done", "q=" + "a" * 201):
        assert client.get(f"/api/cases?{query}").status_code == 422
    for query in ("q=docs", "q=rebooted"):
        assert len(client.get(f"/api/cases?{query}").json()) == 1
