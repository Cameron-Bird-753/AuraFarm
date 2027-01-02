"""The command line, and its ``user`` command: ``python -m aurafarm_hub user add|passwd|list``.

It makes the first admin and resets forgotten passwords. Whoever can run it already
controls the database file, so it asks for no login.
"""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
import warnings
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

from pydantic import ValidationError

from aurafarm_hub.auth.passwords import check_length, hash_password, normalize_password
from aurafarm_hub.config import Settings, load_settings
from aurafarm_hub.store import Store, StoreError, UserExistsError, normalize_username
from aurafarm_hub.store.auth import ROLES


class _CommandError(Exception):
    """A plain message for the person at the terminal."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        """Show the usage, but not the arguments: one of them may be a password."""
        self.print_usage(sys.stderr)
        if message.startswith("argument --role"):
            message = "the role is admin or viewer"
        elif not message.startswith("the following arguments are required"):
            message = "wrong arguments (a password is never an argument)"
        self.exit(2, f"error: {message}\n")


def parse(argv: Sequence[str]) -> argparse.Namespace:
    """Parse the command line; without a subcommand ``command`` is ``None``."""
    parser = _Parser(
        prog="python -m aurafarm_hub",
        description="Run the AuraFarm hub, connect your lab, or manage its users.",
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command")
    setup = commands.add_parser("setup", help="connect your own lab", allow_abbrev=False)
    setup.add_argument("--private-folder", type=Path, help="where your settings and secrets go")
    setup.add_argument(
        "--if-needed", action="store_true", help="do nothing when the hub is configured"
    )
    start = commands.add_parser("start", help="run the hub and open it", allow_abbrev=False)
    start.add_argument("--no-browser", action="store_true", help="only print the address")
    user = commands.add_parser("user", help="manage users", allow_abbrev=False)
    actions = user.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="add a user", allow_abbrev=False)
    add.add_argument("name")
    add.add_argument("--role", required=True, choices=ROLES)
    passwd = actions.add_parser("passwd", help="set a new password", allow_abbrev=False)
    passwd.add_argument("name")
    for command in (add, passwd):
        command.add_argument(
            "--password-stdin", action="store_true", help="read the password as one line"
        )
    actions.add_parser("list", help="list the users", allow_abbrev=False)
    actions.add_parser("first-admin", help="add an admin if there is none", allow_abbrev=False)
    return parser.parse_args(argv)


def run(args: argparse.Namespace, env: Mapping[str, str] | None) -> int:
    """Run one ``user`` command and return the exit code."""
    try:
        _run(args, _settings(env))
    except (_CommandError, StoreError, sqlite3.Error, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\ncancelled", file=sys.stderr)
        return 1
    return 0


def _settings(env: Mapping[str, str] | None) -> Settings:
    try:
        return load_settings(env)
    except ValidationError as exc:
        raise _CommandError("; ".join(error["msg"] for error in exc.errors())) from None
    except ValueError as exc:
        raise _CommandError(str(exc)) from None


def _run(args: argparse.Namespace, settings: Settings) -> None:
    path = settings.db_path.resolve()
    if args.action == "first-admin":
        _first_admin(path)
        return
    print(f"database: {path}")
    if args.action != "add" and not path.exists():
        raise _CommandError("there is no database at this path; 'user add' creates it")
    if args.action != "list":
        try:
            name = normalize_username(args.name)
        except ValueError as exc:
            raise _CommandError(str(exc)) from None
    store = Store.open(path)
    try:
        if args.action == "list":
            _list(store)
        elif args.action == "add":
            _add(store, name, args)
        else:
            _passwd(store, name, args)
    finally:
        store.close()


def _list(store: Store) -> None:
    for user in store.list_users():
        print(f"{user.username}  {user.role}{'  disabled' if user.disabled else ''}")


def _first_admin(path: Path) -> None:
    """Ask for an admin until there is one; say nothing when there already is."""
    store = Store.open(path)
    try:
        if any(user.role == "admin" and not user.disabled for user in store.list_users()):
            return
        print("Nobody can sign in yet. Make the first admin of AuraFarm.")
        while True:
            try:
                name = normalize_username(input("Name [admin]: ").strip() or "admin")
                if store.find_user(name) is not None:
                    raise UserExistsError("that name is taken")
                print("Choose a password of at least 12 characters. It is not shown.")
                user = store.create_user(name, "admin", hash_password(_ask()), datetime.now(UTC))
            except (_CommandError, UserExistsError, ValueError) as exc:
                print(f"Not yet: {exc}")
                continue
            print(f"added {user.username} (admin)")
            return
    finally:
        store.close()


def _add(store: Store, name: str, args: argparse.Namespace) -> None:
    if store.find_user(name) is not None:
        raise UserExistsError("that name is taken")
    user = store.create_user(name, args.role, _new_password_hash(args), datetime.now(UTC))
    print(f"added {user.username} ({user.role})")


def _passwd(store: Store, name: str, args: argparse.Namespace) -> None:
    found = store.find_user(name)
    if found is None:
        raise _CommandError("there is no user with that name")
    user = found[0]
    store.update_user(user.id, datetime.now(UTC), password_hash=_new_password_hash(args))
    print(f"new password set for {user.username}; the user is signed out everywhere")
    if user.disabled:
        print("this user is still disabled")


def _new_password_hash(args: argparse.Namespace) -> str:
    password = _read_line() if args.password_stdin else _ask()
    try:
        return hash_password(password)
    except ValueError as exc:
        raise _CommandError(str(exc)) from None


def _read_line() -> str:
    """One line of standard input, as UTF-8 whatever the terminal's encoding is."""
    try:
        text = sys.stdin.buffer.readline().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _CommandError("the password on standard input is not UTF-8") from None
    return text.removesuffix("\n").removesuffix("\r")


def _ask() -> str:
    with warnings.catch_warnings():
        # Without a terminal getpass would warn and then show what is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            password = getpass.getpass("Password: ")
            try:
                check_length(normalize_password(password))
            except ValueError as exc:
                raise _CommandError(str(exc)) from None
            if getpass.getpass("Repeat the password: ") != password:
                raise _CommandError("the passwords are not the same")
        except getpass.GetPassWarning:
            raise _CommandError("no terminal to ask on; use --password-stdin") from None
    return password
