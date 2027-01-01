"""Tests for the fixture recorder CLI (plain sync tests: ``main`` uses asyncio.run)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from aurafarm_sdk.fixtures import REDACTED, fixture_filename
from aurafarm_sdk.record import main

BASE_ARGS = ["--base-url", "https://lab.example"]


def paths_file(tmp_path: Path, text: str) -> Path:
    target = tmp_path / "paths.txt"
    target.write_text(text, encoding="utf-8")
    return target


def run_main(tmp_path: Path, paths: Path, handler, *extra: str) -> int:
    out = tmp_path / "out"
    return main(
        [*BASE_ARGS, "--out", str(out), "--paths-file", str(paths), *extra],
        transport=httpx.MockTransport(handler),
    )


def read_fixture(out_dir: Path, method: str, path: str, query: dict[str, str] | None = None):
    return json.loads((out_dir / fixture_filename(method, path, query)).read_text())


def test_main_writes_one_redacted_fixture_per_path(tmp_path: Path, monkeypatch, capsys) -> None:
    token = "header-secret-value"
    monkeypatch.setenv("LAB_TOKEN", token)
    paths = paths_file(tmp_path, "# fixtures for the status page\n/api/status\n/api/nodes?page=2\n")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == token
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"ok": True, "token": "body-token-value"})
        return httpx.Response(200, json={"page": 2, "echo": f"prefix {token}"})

    code = run_main(tmp_path, paths, handler, "--header-env", "Authorization=LAB_TOKEN")

    out = tmp_path / "out"
    assert code == 0
    assert sorted(path.name for path in out.glob("*.json")) == sorted(
        [
            fixture_filename("GET", "/api/status"),
            fixture_filename("GET", "/api/nodes", {"page": "2"}),
        ]
    )
    status_fixture = read_fixture(out, "GET", "/api/status")
    assert status_fixture["method"] == "GET"
    assert status_fixture["path"] == "/api/status"
    assert status_fixture["query"] == {}
    assert status_fixture["status"] == 200
    assert status_fixture["body"] == {"ok": True, "token": REDACTED}
    nodes_fixture = read_fixture(out, "GET", "/api/nodes", {"page": "2"})
    assert nodes_fixture["query"] == {"page": "2"}
    assert nodes_fixture["body"] == {"page": 2, "echo": "prefix <redacted>"}
    captured = capsys.readouterr()
    assert captured.out.count("wrote ") == 2
    assert "recorded 2 of 2 request(s)" in captured.out
    assert token not in captured.out + captured.err


def test_paths_file_keeps_comments_and_queries_out_of_the_path(tmp_path: Path, capsys) -> None:
    paths = paths_file(tmp_path, "\n# a comment\n/api/items?page=2  # inline comment\n")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/items"
        assert request.url.params["page"] == "2"
        return httpx.Response(200, json={"items": []})

    code = run_main(tmp_path, paths, handler)

    assert code == 0
    fixture = read_fixture(tmp_path / "out", "GET", "/api/items", {"page": "2"})
    assert fixture["body"] == {"items": []}


def test_missing_header_environment_variable_is_a_clear_error(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.delenv("MISSING_TOKEN", raising=False)
    paths = paths_file(tmp_path, "/api/status\n")
    requested: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request)
        return httpx.Response(200, json={})

    code = run_main(tmp_path, paths, handler, "--header-env", "Authorization=MISSING_TOKEN")

    captured = capsys.readouterr()
    assert code == 1
    assert "MISSING_TOKEN" in captured.err
    assert "Traceback" not in captured.err
    assert requested == []


def test_sensitive_query_key_is_refused_before_any_request(tmp_path: Path, capsys) -> None:
    paths = paths_file(tmp_path, "/api/secret?api_key=abc123\n")
    requested: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request)
        return httpx.Response(200, json={})

    code = run_main(tmp_path, paths, handler)

    captured = capsys.readouterr()
    assert code == 1
    assert "api_key" in captured.err
    assert requested == []
    assert list((tmp_path / "out").glob("*.json")) == []


def test_a_failed_request_exits_with_code_1(tmp_path: Path, capsys) -> None:
    paths = paths_file(tmp_path, "/api/status\n")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    code = run_main(tmp_path, paths, handler)

    captured = capsys.readouterr()
    assert code == 1
    assert "HTTP 401" in captured.err
    assert list((tmp_path / "out").glob("*.json")) == []


def test_a_bad_header_env_argument_is_a_clear_error(tmp_path: Path, capsys) -> None:
    paths = paths_file(tmp_path, "/api/status\n")

    code = run_main(
        tmp_path, paths, lambda request: httpx.Response(200), "--header-env", "noequals"
    )

    captured = capsys.readouterr()
    assert code == 1
    assert "NAME=ENVVAR" in captured.err


@pytest.mark.parametrize("base_url", ["ftp://lab.example", "http://lab.example"])
def test_invalid_base_url_exits_with_code_1(tmp_path: Path, capsys, base_url: str) -> None:
    paths = paths_file(tmp_path, "/api/status\n")
    out = tmp_path / "out"

    code = main(
        ["--base-url", base_url, "--out", str(out), "--paths-file", str(paths)],
        transport=httpx.MockTransport(lambda request: httpx.Response(200)),
    )

    assert code == 1
    assert "invalid HTTP settings" in capsys.readouterr().err


def test_query_with_a_secret_value_is_refused_before_any_request(tmp_path: Path, capsys) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request may be sent")

    for query in ("src=rtsp://u:fake-pass@192.0.2.1/s", "authSig=fake-pass"):
        paths = tmp_path / "paths.txt"
        paths.write_text(f"/api/x?{query}\n", encoding="utf-8")
        code = main(
            [
                "--base-url=https://lab.example",
                f"--out={tmp_path / 'out'}",
                f"--paths-file={paths}",
            ],
            transport=httpx.MockTransport(handler),
        )

        assert code == 1
        assert "fake-pass" not in capsys.readouterr().err
