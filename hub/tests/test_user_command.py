"""Tests for ``python -m aurafarm_hub user ...``. They use a database in a temp folder."""

from __future__ import annotations

import getpass
import io
import warnings
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
import uvicorn
from aurafarm_hub.__main__ import main
from aurafarm_hub.auth.passwords import verify_password
from aurafarm_hub.store import Store

PASSWORD = "made-up pässword 1"
OTHER = "made-up password 2"


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {"AURAFARM_DATA": str(tmp_path / "data")}


@pytest.fixture(autouse=True)
def no_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("a user command must not start the hub")

    monkeypatch.setattr(uvicorn, "run", fail)
    yield


def _pipe(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    # A Windows code page, to prove the bytes are read as UTF-8.
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(data), encoding="cp1252"))


def _type(monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
    left = list(answers)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: left.pop(0))


def _store(env: dict[str, str]) -> closing[Store]:
    return closing(Store.open(Path(env["AURAFARM_DATA"]) / "aurafarm.db"))


def _stored_hash(env: dict[str, str], name: str) -> str:
    with _store(env) as store:
        found = store.find_user(name)
    assert found is not None
    return found[1]


@pytest.mark.parametrize("end", [b"\n", b"\r\n", b"", b"\nsecond line\n"])
def test_add_with_a_password_from_stdin(
    env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    end: bytes,
) -> None:
    _pipe(monkeypatch, PASSWORD.encode() + end)

    assert main(["user", "add", "Ada", "--role", "admin", "--password-stdin"], env) == 0

    out, err = capsys.readouterr()
    assert str((Path(env["AURAFARM_DATA"]) / "aurafarm.db").resolve()) in out
    assert "added ada (admin)" in out
    assert PASSWORD not in out + err
    assert "scrypt" not in out + err
    assert verify_password(PASSWORD, _stored_hash(env, "ada"))


def test_add_asks_twice(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    _type(monkeypatch, PASSWORD, PASSWORD)

    assert main(["user", "add", "ada", "--role", "viewer"], env) == 0

    assert verify_password(PASSWORD, _stored_hash(env, "ada"))


def test_an_emoji_typed_in_a_windows_terminal(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _type(monkeypatch, *["made-up key \ud83d\udd11"] * 2, "made-up key \ud83d")

    assert main(["user", "add", "ada", "--role", "viewer"], env) == 0
    assert verify_password("made-up key \U0001f511", _stored_hash(env, "ada"))
    assert main(["user", "add", "bob", "--role", "viewer"], env) == 1
    assert "not valid text" in capsys.readouterr().err


def test_passwd_ends_the_sessions_and_list_shows_the_users(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(UTC)
    _type(monkeypatch, *[PASSWORD] * 4, OTHER, OTHER)
    assert main(["user", "add", "eve", "--role", "viewer"], env) == 0
    assert main(["user", "add", "ada", "--role", "admin"], env) == 0
    with _store(env) as store:
        ada, stored = store.find_user("ada") or pytest.fail("no user")
        token = store.create_session(ada.id, stored, now)
        eve, _ = store.find_user("eve") or pytest.fail("no user")
        store.update_user(eve.id, now, disabled=True)
    assert token is not None

    assert main(["user", "passwd", "ADA"], env) == 0

    assert verify_password(OTHER, _stored_hash(env, "ada"))
    with _store(env) as store:
        assert store.session_user(token, now) is None
    capsys.readouterr()
    assert main(["user", "list"], env) == 0
    out = capsys.readouterr().out
    assert out.startswith("database: ")
    assert out.splitlines()[1:] == ["ada  admin", "eve  viewer  disabled"]


def test_errors_are_plain_and_change_nothing(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(argv: list[str], *answers: str) -> str:
        _type(monkeypatch, *answers)
        assert main(["user", *argv], env) == 1
        err = capsys.readouterr().err
        assert err.startswith("error: ")
        assert "Traceback" not in err
        assert not any(answer in err for answer in answers)
        return err

    assert "no database" in refused(["list"])
    assert "no database" in refused(["passwd", "ada"])
    assert not Path(env["AURAFARM_DATA"]).exists()
    assert "12 to 128" in refused(["add", "ada", "--role", "admin"], "too short")
    assert "not the same" in refused(["add", "ada", "--role", "admin"], PASSWORD, OTHER)
    assert "a name needs" in refused(["add", "a b", "--role", "admin"])
    with _store(env) as store:
        assert store.list_users() == []

    _type(monkeypatch, PASSWORD, PASSWORD)
    assert main(["user", "add", "ada", "--role", "admin"], env) == 0
    assert "taken" in refused(["add", "ada", "--role", "viewer"])
    assert "no user" in refused(["passwd", "bob"])


def test_bad_input_and_settings(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = ["user", "add", "ada", "--role", "admin"]
    _pipe(monkeypatch, b"\xff\xfe not utf-8 at all\n")
    assert main([*command, "--password-stdin"], env) == 1
    assert "not UTF-8" in capsys.readouterr().err
    _pipe(monkeypatch, b"")
    assert main([*command, "--password-stdin"], env) == 1

    def no_terminal(prompt: str) -> str:
        warnings.warn("can not control echo", getpass.GetPassWarning, stacklevel=2)
        return PASSWORD

    monkeypatch.setattr(getpass, "getpass", no_terminal)
    assert main(command, env) == 1
    assert "--password-stdin" in capsys.readouterr().err

    def interrupt(prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(getpass, "getpass", interrupt)
    assert main(command, env) == 1
    assert main(command, {**env, "AURAFARM_MODE": "nope"}) == 1
    assert "mode must be" in capsys.readouterr().err
    assert main(command, {**env, "AURAFARM_MODE": "live"}) == 1


@pytest.mark.parametrize(
    "extra",
    [
        [PASSWORD],
        ["--password", PASSWORD],
        [f"--password={PASSWORD}"],
        [f"--password-stdin={PASSWORD}"],
    ],
)
def test_a_password_is_never_an_argument(
    env: dict[str, str], capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["user", "add", "ada", "--role", "admin", *extra], env)

    assert stop.value.code == 2
    out, err = capsys.readouterr()
    assert PASSWORD not in out + err
    assert "never an argument" in err


@pytest.mark.parametrize("role", [["--role", "owner"], ["--role"]])
def test_a_wrong_role_names_the_right_ones(
    env: dict[str, str], capsys: pytest.CaptureFixture[str], role: list[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["user", "add", "ada", *role], env)

    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "error: the role is admin or viewer" in err
    assert "owner" not in err


@pytest.mark.parametrize("argv", [["user"], ["user", "add", "ada"], ["user", "drop"], ["nope"]])
def test_wrong_commands_exit_non_zero(env: dict[str, str], argv: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(argv, env)
    assert stop.value.code == 2
