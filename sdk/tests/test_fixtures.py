"""Tests for recorded HTTP fixtures: file names, replay and redaction."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from aurafarm_sdk.fixtures import (
    REDACTED,
    ReplayTransport,
    fixture_filename,
    redact_json,
)
from aurafarm_sdk.http import AdapterHttpError, HttpConfig, get_json, make_client
from aurafarm_sdk.models import ErrorCode

BASE = {"http": {"base_url": "https://lab.example"}}


def write_fixture(
    directory: Path,
    *,
    method: str = "GET",
    path: str,
    query: dict[str, str] | None = None,
    status: int = 200,
    body: Any,
) -> Path:
    """Write one fixture file with the name the rule prescribes."""
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / fixture_filename(method, path, query)
    target.write_text(
        json.dumps(
            {
                "method": method,
                "path": path,
                "query": query or {},
                "status": status,
                "body": body,
            }
        ),
        encoding="utf-8",
    )
    return target


def test_file_name_without_query() -> None:
    assert fixture_filename("GET", "/api/status") == "get__api_status.json"


def test_file_name_with_query_has_the_sorted_query_hash_suffix() -> None:
    name = fixture_filename("GET", "/api/items", {"b": "2", "a": "1"})

    assert name == "get__api_items__d53cf64e.json"


def test_file_name_changes_with_the_query() -> None:
    first = fixture_filename("GET", "/api/items", {"page": "1"})
    second = fixture_filename("GET", "/api/items", {"page": "2"})

    assert first != second


async def test_recorded_file_is_replayed_through_make_client(tmp_path: Path) -> None:
    write_fixture(tmp_path, path="/api/status", body={"status": "ok"})
    transport = ReplayTransport(tmp_path)
    cfg = HttpConfig.from_config(BASE)

    async with make_client(cfg, transport=transport) as client:
        body = await get_json(client, "/api/status")

    assert body == {"status": "ok"}
    assert transport.unmatched == []


async def test_query_selects_the_matching_fixture(tmp_path: Path) -> None:
    write_fixture(tmp_path, path="/api/items", query={"page": "1"}, body={"page": 1})
    write_fixture(tmp_path, path="/api/items", query={"page": "2"}, body={"page": 2})
    transport = ReplayTransport(tmp_path)
    cfg = HttpConfig.from_config(BASE)

    async with make_client(cfg, transport=transport) as client:
        body = await get_json(client, "/api/items", params={"page": "2"})

    assert body == {"page": 2}
    assert transport.unmatched == []


async def test_unmatched_request_returns_599_and_is_listed(tmp_path: Path) -> None:
    write_fixture(tmp_path, path="/api/status", body={"status": "ok"})
    transport = ReplayTransport(tmp_path)
    cfg = HttpConfig.from_config(BASE)

    async with make_client(cfg, transport=transport) as client:
        response = await client.get("/api/missing")

    assert response.status_code == 599
    assert response.json() == {"error": "no fixture"}
    assert transport.unmatched == ["GET /api/missing"]


async def test_unmatched_request_through_get_json_is_degraded(tmp_path: Path) -> None:
    transport = ReplayTransport(tmp_path)
    cfg = HttpConfig.from_config(BASE)

    async with make_client(cfg, transport=transport) as client:
        with pytest.raises(AdapterHttpError) as excinfo:
            await get_json(client, "/api/missing")

    assert excinfo.value.code == ErrorCode.DEGRADED
    assert excinfo.value.detail == "HTTP 599"
    assert transport.unmatched == ["GET /api/missing"]


def test_redact_json_hides_sensitive_keys_at_any_depth() -> None:
    data = {
        "token": "top",
        "nested": {
            "password": "deep",
            "api_key": "key",
            "items": [{"secret": "item-secret", "name": "keep"}],
        },
    }

    assert redact_json(data, keys=(), values=[]) == {
        "token": REDACTED,
        "nested": {
            "password": REDACTED,
            "api_key": REDACTED,
            "items": [{"secret": REDACTED, "name": "keep"}],
        },
    }


@pytest.mark.parametrize(
    "key",
    ["access_token", "client_secret", "db_password", "user_passwd", "my_api_key", "session_cookie"],
)
def test_redact_json_sees_sensitive_fragments_inside_longer_names(key: str) -> None:
    assert redact_json({key: "value"}, keys=(), values=[]) == {key: REDACTED}


def test_redact_json_hides_extra_keys() -> None:
    data = {"X-Custom": "value", "keep": "value"}

    assert redact_json(data, keys=["x-custom"], values=[]) == {
        "X-Custom": REDACTED,
        "keep": "value",
    }


def test_redact_json_replaces_known_values_inside_strings() -> None:
    token = "s3cr3t-token-value"
    data = {"message": f"the token {token} arrived", "plain": "unchanged"}

    result = redact_json(data, keys=(), values=[token])

    assert result == {"message": "the token <redacted> arrived", "plain": "unchanged"}


def test_redact_json_ignores_short_values() -> None:
    assert redact_json({"message": "abc"}, keys=(), values=["abc"]) == {"message": "abc"}


def test_redact_json_does_not_mutate_the_input() -> None:
    data = {"token": "value", "list": [{"secret": "value"}]}

    result = redact_json(data, keys=(), values=[])

    assert result is not data
    assert data == {"token": "value", "list": [{"secret": "value"}]}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("rtsp://u:fake@192.0.2.1:554/s", "rtsp://<redacted>@192.0.2.1:554/s"),
        ("-i rtsp://u:f@ke/1@h/s -c copy", "-i rtsp://<redacted>@h/s -c copy"),
        ("https://fake@h/s", "https://<redacted>@h/s"),
        ("/x?authSig=fake&width=5", "/x?authSig=<redacted>&width=5"),
        ("/x?a=1&TOKEN=fake", "/x?a=1&TOKEN=<redacted>"),
        ("/x?access_token=fake", "/x?access_token=<redacted>"),
        ("/x?X-Amz-Signature=fake", "/x?X-Amz-Signature=<redacted>"),
        ("/x?Password=fake&key=fake", "/x?Password=<redacted>&key=<redacted>"),
        (
            "/p?url=rtsp%3A%2F%2Fu%3Afake%40h%2Fs%3Ftoken%3Dfake",
            "/p?url=rtsp%3A%2F%2F<redacted>%40h%2Fs%3Ftoken%3D<redacted>",
        ),
        ("login eyJhbGci.eyJpc3Mi.c2ln ok", "login <redacted> ok"),
    ],
)
def test_redact_json_hides_secrets_inside_values(value: str, expected: str) -> None:
    data = [{"entity_id": "media_player.den", "state": value, "attributes": {"any": [value]}}]

    result = redact_json(data, keys=(), values=[])

    assert result == [
        {"entity_id": "media_player.den", "state": expected, "attributes": {"any": [expected]}}
    ]
    assert redact_json(result, keys=(), values=[]) == result


@pytest.mark.parametrize(
    "value",
    [
        "rtsp://*:*@192.0.2.10:554/stream1",
        "http://host.example:8123/a@b",
        "/api/camera_proxy/camera.driveway?sample=1",
        "mail alex@example.invalid at 10:00",
        "0.17.0-f0d69f7",
    ],
)
def test_redact_json_keeps_harmless_values(value: str) -> None:
    assert redact_json({"v": value}, keys=(), values=[]) == {"v": value}
