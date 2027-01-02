"""``start``: the port check, the browser, the settings file and the first admin."""

from __future__ import annotations

import builtins
import getpass
import json
import socket
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import uvicorn
from aurafarm_hub import __main__, start
from aurafarm_hub.app import create_app
from aurafarm_hub.config import Settings, load_settings, saved_config_pointer, with_saved_config
from aurafarm_hub.store import Store
from fastapi.testclient import TestClient

PASSWORD = "made-up password 1"


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    urls: list[str] = []
    monkeypatch.setattr(start.webbrowser, "open", urls.append)
    return urls


def _server(body: bytes) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def servers() -> Iterator[list[HTTPServer]]:
    made: list[HTTPServer] = []
    yield made
    for server in made:
        server.shutdown()
        server.server_close()


def test_a_free_port_goes_on() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert start.before(Settings(port=port), open_browser=True) is None


def test_a_port_of_another_program_is_named(
    servers: list[HTTPServer], opened: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    servers.append(_server(b'{"hello": 1}'))
    port = servers[0].server_port
    assert start.before(Settings(port=port), open_browser=True) == 3
    assert f"port {port} is used by another program" in capsys.readouterr().err
    assert opened == []


def _hub(run: str, mode: str = "live") -> bytes:
    return json.dumps({"status": "ok", "mode": mode, "contract": 1, "run": run}).encode()


def _live(folder: Path, port: int) -> Settings:
    return Settings(mode="live", port=port, inventory_dir=folder / "inv", data_dir=folder)


def test_a_hub_that_runs_already_is_opened(
    tmp_path: Path, servers: list[HTTPServer], opened: list[str]
) -> None:
    servers.append(_server(_hub("abc")))
    settings = _live(tmp_path, servers[0].server_port)
    start.remember_run(settings, "abc")
    assert start.before(settings, open_browser=False) == 0
    assert opened == []
    assert start.before(settings, open_browser=True) == 0
    assert opened == [f"http://127.0.0.1:{settings.port}/"]


@pytest.mark.parametrize("other", ["demo", "inventory", "run", "no record"])
def test_a_hub_with_other_data_is_not_taken_for_this_one(
    tmp_path: Path,
    servers: list[HTTPServer],
    opened: list[str],
    capsys: pytest.CaptureFixture[str],
    other: str,
) -> None:
    servers.append(_server(_hub("abc", "demo" if other == "demo" else "live")))
    settings = _live(tmp_path, servers[0].server_port)
    if other != "no record":
        start.remember_run(settings, "xyz" if other == "run" else "abc")
    if other == "inventory":
        settings = settings.model_copy(update={"inventory_dir": tmp_path / "another"})
    assert start.before(settings, open_browser=True) == 3
    said = capsys.readouterr().err
    assert "other data" in said
    assert ("demo mode" if other == "demo" else "live mode") in said
    assert opened == []


def test_a_real_hub_is_known_again(tmp_path: Path) -> None:
    demo = Settings(data_dir=tmp_path)
    with TestClient(create_app(demo)) as client:
        body = client.get("/api/health").json()
        assert start._is_mine(demo, body)
        assert not start._is_mine(demo.model_copy(update={"inventory_dir": tmp_path}), body)


def test_the_browser_opens_once_the_hub_answers(
    servers: list[HTTPServer], opened: list[str]
) -> None:
    servers.append(_server(b"{}"))
    start.announce(Settings(port=servers[0].server_port), open_browser=True)
    end = time.monotonic() + 5
    while not opened and time.monotonic() < end:
        time.sleep(0.02)
    assert len(opened) == 1


def test_addresses() -> None:
    assert start.address(Settings(host="::1")) == "http://[::1]:8470/"
    assert start.address(Settings(host="0.0.0.0")) == "http://127.0.0.1:8470/"


# --- the settings file -------------------------------------------------------


def _config(folder: Path, text: str) -> dict[str, str]:
    path = folder / "aurafarm.yaml"
    path.write_text(text, encoding="utf-8")
    return {"AURAFARM_CONFIG": str(path)}


def test_paths_count_from_the_file_and_the_environment_wins(tmp_path: Path) -> None:
    env = _config(
        tmp_path, "mode: live\nport: 9001\ninventory_dir: inv\ndata_dir: data\nsecrets_dir: s\n"
    )
    settings = load_settings(env)
    assert (settings.mode, settings.port) == ("live", 9001)
    assert settings.inventory_dir == tmp_path / "inv"
    assert settings.secrets_dir == tmp_path / "s"
    assert settings.db_path == tmp_path / "data" / "aurafarm.db"

    env |= {"AURAFARM_PORT": "9002", "AURAFARM_DATA": str(tmp_path / "other")}
    settings = load_settings(env)
    assert settings.port == 9002
    assert settings.db_path == tmp_path / "other" / "aurafarm.db"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("auth: 'off'\n", "unknown setting 'auth'"),
        ("password: hunter2\n", "unknown setting 'password'"),
        ("- a\n", "expected lines"),
        ("mode: [\n", "not valid YAML"),
        ("inventory_dir: 5\n", "must be a path"),
        ("mode: live\n", "live mode needs"),
    ],
)
def test_a_bad_settings_file_is_named(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message) as error:
        load_settings(_config(tmp_path, text))
    assert "hunter2" not in str(error.value)


def test_the_remembered_file_is_for_whoever_sets_nothing_by_hand(tmp_path: Path) -> None:
    assert with_saved_config({}, tmp_path) == {}
    pointer = saved_config_pointer(tmp_path)
    pointer.parent.mkdir()
    pointer.write_text("/private/aurafarm.yaml\n", encoding="utf-8")

    assert with_saved_config({"AURAFARM_PORT": "1"}, tmp_path) == {
        "AURAFARM_PORT": "1",
        "AURAFARM_CONFIG": str(Path("/private/aurafarm.yaml")),
    }
    for name in ("AURAFARM_CONFIG", "AURAFARM_MODE", "AURAFARM_INVENTORY"):
        assert with_saved_config({name: ""}, tmp_path) == {name: ""}


def test_a_hub_that_cannot_start_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: pytest.fail("it started"))
    assert __main__.main([], {"AURAFARM_PORT": "x"}) == 2
    assert capsys.readouterr().err.startswith("error: port: ")
    assert __main__.main([], {"AURAFARM_INVENTORY": str(tmp_path)}) == 2
    assert "vlans.yaml: file not found" in capsys.readouterr().err


# --- the first admin -----------------------------------------------------------


def test_first_admin_asks_until_there_is_one_and_then_never_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {"AURAFARM_DATA": str(tmp_path)}
    names = ["not a name", "", "", "robin"]
    secrets = ["too short", PASSWORD, "another password", PASSWORD, PASSWORD]
    monkeypatch.setattr(builtins, "input", lambda prompt: names.pop(0))
    monkeypatch.setattr(getpass, "getpass", lambda prompt: secrets.pop(0))

    assert __main__.main(["user", "first-admin"], env) == 0
    shown = capsys.readouterr()
    assert "12 to 128" in shown.out
    assert "not the same" in shown.out
    assert PASSWORD not in shown.out + shown.err
    store = Store.open(tmp_path / "aurafarm.db")
    assert [(user.username, user.role) for user in store.list_users()] == [("robin", "admin")]
    store.close()

    assert __main__.main(["user", "first-admin"], env) == 0  # no answers are left to give
    assert capsys.readouterr().out == ""
