"""The ``setup`` command: questions, connection tests, and one write at the end.

See ``docs/architecture/first-run-spec.md`` section 3. Nothing is written before the person
has seen what will be, and a typed secret is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import re
import sys
import tempfile
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from aurafarm_sdk.ids import SLUG_PATTERN
from aurafarm_sdk.loader import load_adapter
from pydantic import ValidationError

from aurafarm_hub.config import (
    CONFIG_FILE,
    CONFIG_VAR,
    ENV_VARS,
    Settings,
    load_settings,
    problem_text,
    saved_config,
    saved_config_pointer,
    with_saved_config,
)
from aurafarm_hub.inventory import Inventory, load_inventory
from aurafarm_hub.inventory.loader import HOST_FILE, SERVICE_FILE
from aurafarm_hub.registry import INSTANCES_FILE, Instance, Registry, load_instances
from aurafarm_hub.secrets import (
    ENV_PREFIX,
    ChainProvider,
    EnvProvider,
    FileProvider,
    ScopedSecrets,
    SecretMissingError,
    SecretProvider,
    SecretUnreadableError,
    env_name,
)
from aurafarm_hub.setup import files
from aurafarm_hub.setup.draft import (
    GUESTS,
    Additions,
    Found,
    draft,
    guests,
    is_running,
    offered,
    without_cluster_copies,
)
from aurafarm_hub.setup.probe import (
    KINDS,
    Kind,
    MakeTransport,
    Problem,
    Result,
    network_transport,
    plain,
    probe,
)
from aurafarm_hub.start import hub_runs

#: Problems that another certificate file can solve.
_CERTIFICATE = frozenset({"certificate_unknown", "certificate", "settings"})


class SetupError(Exception):
    """A plain message; nothing was written."""


class Terminal:
    """Questions and answers. Tests use another one."""

    def say(self, text: str = "") -> None:
        print(text, flush=True)

    def ask(self, question: str) -> str:
        return input(question).strip()

    def hidden(self, question: str) -> str:
        """Ask without showing what is typed, and refuse to ask where that cannot be done."""
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                if not sys.stdin.isatty():
                    raise getpass.GetPassWarning
                return getpass.getpass(question).strip()
            except getpass.GetPassWarning:
                raise SetupError(
                    "a secret can only be typed in a terminal. Run setup in one, or save the "
                    "secret as a file in the secrets folder first."
                ) from None


class _Typed:
    """Secrets typed in this run, before they are saved."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self.values.get(name)


@dataclass
class _Connection:
    """One instance: what it was, and what the person wants it to be."""

    kind: Kind
    instance: str
    http: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    existing: bool = False
    result: Result | None = None

    @property
    def label(self) -> str:
        return f"{self.kind.title} ({self.instance})"

    def full_config(self) -> dict[str, Any]:
        http = {key: value for key, value in self.http.items() if value is not None}
        return {**self.config, "http": http}

    def secret_name(self, name: str) -> str:
        return f"{self.kind.adapter}__{self.instance}__{name}"


def clean_address(text: str) -> str:
    """``https://name[:port]`` from what a person types or copies from a browser."""
    text = text.strip().strip("\"'")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise ValueError("this is not an address") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("an address starts with https:// or http://")
    if parts.username is not None or parts.password is not None:
        raise ValueError("leave the name and password out of the address")
    host = parts.hostname or ""
    if not re.fullmatch(r"[\w.-]+|[0-9a-f:.]+", host) or host.strip(".-") == "":
        raise ValueError("this is not an address")
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme.lower()}://{shown}{f':{port}' if port is not None else ''}"


def parse_choice(text: str, count: int) -> set[int]:
    """``1,3,5-7`` as positions from 0; ``ValueError`` says what is wrong."""
    chosen: set[int] = set()
    for part in re.split(r"[,\s]+", text.strip()):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if match is None:
            raise ValueError("type numbers such as 1,3,5-7, or all, or none")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise ValueError(f"the numbers go from 1 to {count}")
        chosen.update(range(first - 1, last))
    return chosen


class Wizard:
    def __init__(
        self,
        talk: Terminal,
        settings: Settings,
        private: Path,
        env: Mapping[str, str],
        make_transport: MakeTransport = network_transport,
    ) -> None:
        self.talk = talk
        self.settings = settings
        self.private = private
        self.make_transport = make_transport
        self.env_secrets = EnvProvider(env)
        self.typed = _Typed()
        self.saved = FileProvider(settings.secrets_dir)
        self.adapters: dict[str, tuple[set[str], type]] = {}
        for kind in KINDS:
            manifest, adapter_class = load_adapter(settings.adapters_dir / kind.adapter)
            self.adapters[kind.adapter] = (set(manifest.secrets), adapter_class)
        self.inventory, self.instances = self._read()
        self.writing = False

    # --- reading ---------------------------------------------------------

    def _read(self) -> tuple[Inventory, list[Instance]]:
        directory = self.settings.inventory_dir
        names = [name for name in files.HEADERS if (directory / name).exists()]
        if not names:
            return Inventory(), []
        try:
            with tempfile.TemporaryDirectory() as folder:
                for name in files.HEADERS:  # a file that is not there yet counts as empty
                    text = files.read_text(directory / name)
                    (Path(folder) / name).write_bytes(text.encode("utf-8"))
                return load_inventory(Path(folder)), load_instances(Path(folder) / INSTANCES_FILE)
        except ValueError as exc:
            raise SetupError(
                f"{directory}: {exc}. Correct that file, then run setup again."
            ) from None

    # --- questions -------------------------------------------------------

    def yes(self, question: str, default: bool = True) -> bool:
        while True:
            answer = self.talk.ask(f"{question} [{'Y/n' if default else 'y/N'}] ").lower()
            if answer in ("", "y", "yes", "n", "no"):
                return default if answer == "" else answer[0] == "y"
            self.talk.say("  Type y or n.")

    def _provider(self) -> SecretProvider:
        # The environment comes first in the hub too.
        return ChainProvider([self.env_secrets, self.typed, self.saved])

    def _secrets(self, connection: _Connection) -> ScopedSecrets:
        allowed = self.adapters[connection.kind.adapter][0]
        return ScopedSecrets(
            self._provider(), allowed, connection.kind.adapter, connection.instance
        )

    def _has_secret(self, connection: _Connection, name: str) -> bool:
        try:
            return self._secrets(connection).get(name).strip() != ""
        except (SecretMissingError, SecretUnreadableError):
            return False

    def _ask_address(self, connection: _Connection) -> None:
        kind = connection.kind
        self.talk.say(f"  The address of {kind.title}, as in your browser.")
        self.talk.say(f"  For example {kind.example}")
        while True:
            try:
                url = clean_address(self.talk.ask("  Address: "))
            except ValueError as exc:
                self.talk.say(f"  {exc}. Try again.")
                continue
            if url.startswith("http://"):
                if kind.adapter == "frigate":
                    self.talk.say(
                        "  Frigate needs https://, because the login sends a password. Use its "
                        "port 8971 or your proxy."
                    )
                    continue
                if not self.yes(
                    "  Without https the token can be read on the network. Use it anyway?", False
                ):
                    continue
            connection.http["base_url"] = url
            connection.http["allow_http"] = True if url.startswith("http://") else None
            self.talk.say(f"  Using {url}")
            return

    def _ask_secrets(self, connection: _Connection, *, again: bool) -> None:
        for name, label in connection.kind.secrets:
            if not again and self._has_secret(connection, name):
                continue
            if self.env_secrets.get(connection.secret_name(name)) is not None:
                self.talk.say(
                    f"  The {label} comes from the environment variable "
                    f"{env_name(connection.secret_name(name))}: change it there."
                )
                continue
            while not (value := self.talk.hidden(f"  {label} (not shown): ")):
                self.talk.say("  Nothing was typed.")
            self.typed.values[connection.secret_name(name)] = value

    def _ask_certificate(self, connection: _Connection) -> None:
        answer = self.talk.ask("  Path of the .pem file (empty: none): ").strip("\"'")
        path = Path(answer).expanduser().resolve() if answer else None
        if path is not None and not path.is_file():
            self.talk.say(f"  There is no file {path}.")
            return
        connection.http["ca_bundle"] = None if path is None else str(path)

    # --- one service -----------------------------------------------------

    def _try(self, connection: _Connection) -> Result:
        self.talk.say(f"  Trying {connection.label} at {connection.http['base_url']} ...")
        result = asyncio.run(
            probe(
                connection.kind,
                self.adapters[connection.kind.adapter][1],
                connection.instance,
                connection.full_config(),
                self._secrets(connection),
                self.make_transport,
            )
        )
        connection.result = result
        if result.connected:
            self.talk.say(f"  Connected. {result.detail}")
        return result

    def _menu(self, connection: _Connection, problem: Problem) -> str:
        self.talk.say(f"  Problem: {problem.text}")
        self.talk.say(f"  What to do: {problem.fix}")
        choices = ["t = try again", "a = change the address", "s = enter the secret again"]
        letters = "tas"
        if problem.code in _CERTIFICATE:
            choices.append("c = use a certificate file")
            letters += "c"
        choices.append("k = keep it like this, AuraFarm goes on trying")
        choices.append(
            "l = leave it as it was" if connection.existing else "l = leave it out for now"
        )
        self.talk.say("  " + "\n  ".join(choices))
        while True:
            answer = self.talk.ask("  Your choice [t]: ").lower() or "t"
            if answer[0] in letters + "kl":
                return answer[0]
            self.talk.say("  Type one of the letters.")

    def connect(
        self, connection: _Connection, *, new_address: bool = False, new_secret: bool = False
    ) -> bool:
        """Ask, test and repeat until it works or the person moves on. False: leave it out.

        Every question is asked in here, after the copies that "leave it" goes back to.
        """
        before_http = dict(connection.http)
        before_secrets = dict(self.typed.values)
        if new_address or "base_url" not in connection.http:
            self._ask_address(connection)
        self._ask_secrets(connection, again=new_secret)
        while (problem := self._try(connection).problem) is not None:
            choice = self._menu(connection, problem)
            if choice == "a":
                self._ask_address(connection)
            elif choice == "s":
                self._ask_secrets(connection, again=True)
            elif choice == "c":
                self._ask_certificate(connection)
            elif choice == "k":
                return True
            elif choice == "l":
                connection.http = before_http
                connection.result = None
                self.typed.values = before_secrets
                return False
        return True

    def _known_names(self, kind: Kind) -> list[str]:
        """Instances that have a secret file but are not set up yet."""
        here = {item.instance for item in self.instances if item.adapter == kind.adapter}
        pattern = re.compile(rf"{kind.adapter}__([a-z0-9][a-z0-9-]*)__{kind.secrets[0][0]}")
        folder = self.settings.secrets_dir
        names = sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []
        found = [match[1] for name in names if (match := pattern.fullmatch(name))]
        return [name for name in found if name not in here]

    def look_for_secrets(self) -> None:
        """Say where no saved secret was found, and name files that only miss their place."""
        names = "|".join(f"{kind.adapter}__[a-z0-9-]+__{kind.secrets[0][0]}" for kind in KINDS)
        names += "|".join(f"|{kind.adapter}__[a-z0-9-]+__{kind.secrets[-1][0]}" for kind in KINDS)
        folder = self.settings.secrets_dir

        def there(place: Path, pattern: str) -> list[Path]:
            found = sorted(place.iterdir()) if place.is_dir() else []
            return [path for path in found if re.fullmatch(pattern, path.name) and path.is_file()]

        if not there(folder, names):
            self.talk.say(f"No saved secrets found in {folder}")
        for path in there(self.private, rf"({names})(\.txt)?"):
            name = path.name.removesuffix(".txt")
            self.talk.say(
                f"  {path}: move it into {folder} with the name {name}, then start again."
            )
        for path in there(folder, rf"({names})\.txt"):
            self.talk.say(f"  {path}: take .txt off its name, then run setup again.")

    def _existing(self, kind: Kind) -> list[_Connection]:
        connections = []
        for item in self.instances:
            if item.adapter == kind.adapter:
                http = item.config.get("http")
                connections.append(
                    _Connection(
                        kind,
                        item.instance,
                        dict(http) if isinstance(http, dict) else {},
                        {key: value for key, value in item.config.items() if key != "http"},
                        existing=True,
                    )
                )
        return connections

    def _new_name(self, kind: Kind, used: set[str]) -> str:
        self.talk.say("  A short name for it, in small letters and digits, such as pve2.")
        while True:
            name = self.talk.ask("  Name: ").lower()
            if not re.fullmatch(SLUG_PATTERN, name):
                self.talk.say("  Small letters, digits and - only.")
            elif name in used:
                self.talk.say("  That name is used already.")
            else:
                return name

    def ask_kind(self, kind: Kind) -> list[_Connection]:
        """Everything about one adapter; returns the connections to keep."""
        self.talk.say(f"\n== {kind.title} ==")
        done: list[_Connection] = []
        for connection in self._existing(kind):
            where = connection.http.get("base_url", "no address")
            self.talk.say(f"  {connection.label} is set up: {where}")
            change = not self.yes("  Keep this address and secret?")
            self.connect(connection, new_address=change, new_secret=change)
            done.append(connection)
        names = self._known_names(kind)
        for name in names:
            self.talk.say(f"  A saved secret for {kind.title} ({name}) was found.")
            if self.yes(f"  Connect {kind.title} ({name})?"):
                connection = _Connection(kind, name)
                if self.connect(connection, new_secret=not self.yes("  Use the saved secret?")):
                    done.append(connection)
        if not done and not names and self.yes(f"  Connect {kind.title}?"):
            connection = _Connection(kind, kind.instance)
            if self.connect(connection):
                done.append(connection)
        while (
            kind.adapter == "proxmox"
            and done
            and self.yes("  Add another Proxmox server?", default=False)
        ):
            used = {item.instance for item in done} | set(names)
            connection = _Connection(kind, self._new_name(kind, used))
            if self.connect(connection):
                done.append(connection)
        return done

    # --- the inventory ---------------------------------------------------

    def choose_guests(self, found: list[Found], remembered: set[str]) -> set[str]:
        """Ask which new VMs and containers become services."""
        items = guests(found, self.inventory)
        if not items:
            return set()
        default = {
            index
            for index, item in enumerate(items)
            if is_running(item) and item.id not in remembered
        }
        self.talk.say("\n== Your virtual machines and containers ==")
        for index, item in enumerate(items):
            mark = "*" if index in default else " "
            notes = [GUESTS[item.kind], plain(item.attributes.get("status") or "state unknown")]
            if item.id in remembered:
                notes.append("left out before")
            self.talk.say(f" {mark}{index + 1:>3}  {plain(item.name, 40)}  ({', '.join(notes)})")
        self.talk.say("Which ones do you want to see as services?")
        marked = f"the {len(default)} marked with *" if default else "none of them"
        question = f"Enter = {marked}, or numbers (1,3,5-7), all, none: "
        while True:
            answer = self.talk.ask(question).lower()
            if answer in ("", "all", "none"):
                picked = {"": default, "all": set(range(len(items))), "none": set()}[answer]
                break
            try:
                picked = parse_choice(answer, len(items))
                break
            except ValueError as exc:
                self.talk.say(f"  {exc}")
        return {items[index].id for index in picked}

    def new_texts(self, connections: list[_Connection], added: Additions) -> dict[str, str]:
        """The inventory files that change, with their new text."""
        directory = self.settings.inventory_dir
        old = {name: files.read_text(directory / name) for name in files.HEADERS}
        exists = {name: (directory / name).exists() for name in files.HEADERS}
        new = {name: old[name] if exists[name] else files.HEADERS[name] for name in files.HEADERS}
        fresh = []
        before = {(item.adapter, item.instance): item.config.get("http") for item in self.instances}
        for connection in connections:
            key = (connection.kind.adapter, connection.instance)
            if not connection.existing:
                item = {"adapter": key[0], "instance": key[1], "config": connection.full_config()}
                fresh.append(item)
            elif connection.http != before[key]:
                new[INSTANCES_FILE] = files.change_http(new[INSTANCES_FILE], *key, connection.http)
        new[INSTANCES_FILE] = files.append_items(INSTANCES_FILE, new[INSTANCES_FILE], fresh)
        new[HOST_FILE] = files.append_items(HOST_FILE, new[HOST_FILE], added.hosts)
        new[SERVICE_FILE] = files.append_items(SERVICE_FILE, new[SERVICE_FILE], added.services)
        return {name: text for name, text in new.items() if text != old[name] or not exists[name]}

    def check(self, texts: dict[str, str]) -> None:
        """Load the new inventory from a copy, adapters included, before anything is written."""
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder)
            for name in files.HEADERS:
                text = texts.get(name) or files.read_text(self.settings.inventory_dir / name)
                (copy / name).write_bytes(text.encode("utf-8"))
            try:
                load_inventory(copy)
                Registry(self.settings.model_copy(update={"inventory_dir": copy}))
            except ValueError as exc:
                text = problem_text(exc) if isinstance(exc, ValidationError) else str(exc)
                raise SetupError(f"the new inventory would not load: {text}") from None

    def show(self, connections: list[_Connection], added: Additions, texts: dict[str, str]) -> None:
        self.talk.say("\n== What will be written ==")
        for connection in connections:
            if not connection.existing:
                self.talk.say(f"  + connection  {connection.label}  {connection.http['base_url']}")
        for title, items in (("host", added.hosts), ("service", added.services)):
            for item in items:
                place = f"  on {item['host']}" if "host" in item else ""
                self.talk.say(f"  + {title:<10}  {item['name']}  ({item['id']}){place}")
        if any(item.existing for item in connections) and INSTANCES_FILE in texts:
            self.talk.say(f"  ~ {INSTANCES_FILE}: changed addresses or new connections")
        for name in sorted(self.typed.values):
            old = (self.settings.secrets_dir / name).exists()
            self.talk.say(f"  {'~' if old else '+'} secret      {name}{' (replaced)' * old}")
        if not texts and not self.typed.values:
            self.talk.say("  Nothing new: your inventory already has everything.")
        else:
            self.talk.say(f"  Folder: {self.private}")
            self.talk.say("  What you wrote in your inventory files stays as it is.")

    def run(self, repo_root: Path) -> bool:
        """The whole conversation. False when the person did not want it written."""
        self.look_for_secrets()
        connections = [item for kind in KINDS for item in self.ask_kind(kind)]
        found = [
            Found(item.kind.adapter, item.instance, item.http["base_url"], item.result.entities)
            for item in connections
            if item.result is not None and item.result.entities
        ]
        found, copies = without_cluster_copies(found)
        for name in copies:
            self.talk.say(f"\n{name} is in the same Proxmox cluster: its machines are listed once.")
        remembered = files.read_memory(self.private)
        chosen = self.choose_guests(found, remembered)
        added = draft(found, self.inventory, chosen, remembered)
        texts = self.new_texts(connections, added)
        self.check(texts)
        self.show(connections, added, texts)
        if (texts or self.typed.values) and not self.yes("Write this?"):
            return False
        self._wait_for_stop(connections)
        self.write(texts, remembered | offered(found) | chosen, repo_root)
        waiting = [item for item in connections if item.result and item.result.problem]
        for item in waiting:
            self.talk.say(f"  Still to solve: {item.label}. AuraFarm shows it as not connected.")
        if not connections:
            self.talk.say(
                "  Nothing is connected yet: AuraFarm starts empty and says how to go on."
            )
        return True

    def _wait_for_stop(self, connections: list[_Connection]) -> None:
        """A running hub knows the old address and reads the new secret: it has to stop first."""
        old = {(item.adapter, item.instance): item.config.get("http") for item in self.instances}
        moved = [
            item.label
            for item in connections
            if item.existing
            and (old[item.kind.adapter, item.instance] or {}).get("base_url")
            != item.http.get("base_url")
            and any(item.secret_name(name) in self.typed.values for name, _ in item.kind.secrets)
        ]
        while moved and hub_runs(self.settings):
            self.talk.say(
                f"AuraFarm is running. It would send the new secret of {', '.join(moved)} to the "
                "old address."
            )
            self.talk.ask("Stop it (Ctrl+C in its window), then press Enter here: ")

    def write(self, texts: dict[str, str], memory: set[str], repo_root: Path) -> None:
        directory = self.settings.inventory_dir
        if texts and any(directory.glob("*.yaml")):
            backup = files.back_up(directory, self.private, datetime.now())
            self.talk.say(f"  Your old inventory files were copied to {backup}")
        # All inventory files or none: half of them would hide what is still to add.
        old = {name: files.read_text(directory / name) for name in texts}
        new = [name for name in texts if not (directory / name).exists()]
        try:
            for name, text in texts.items():
                files.write_private(directory / name, text)
        except BaseException:
            self.writing = True
            for name, text in old.items():
                if name in new:
                    (directory / name).unlink(missing_ok=True)
                elif files.read_text(directory / name) != text:
                    files.write_private(directory / name, text)
            self.writing = False
            raise
        self.writing = True
        # After the addresses: a stop in between must not leave a new secret with an old address.
        for name, value in self.typed.values.items():
            try:
                if self.saved.get(name) == value:
                    continue
            except SecretUnreadableError:
                pass  # not text we can read, so another value: it is kept like any old one
            kept = files.replace_secret(self.settings.secrets_dir / name, value)
            if kept is not None:
                text = f"  The old secret was kept as {kept.name}; delete it when all works."
                self.talk.say(text)
        files.write_private(self.private / files.MEMORY_FILE, files.memory_text(memory))
        config = self.private / CONFIG_FILE
        if not config.exists():
            files.write_private(config, files.SETTINGS_TEXT)
        files.write_private(saved_config_pointer(repo_root), f"{config}\n")
        self.talk.say("  Saved.")


def _inside_git(path: Path) -> Path | None:
    return next((item for item in (path, *path.parents) if (item / ".git").exists()), None)


def _ask_private(talk: Terminal, given: Path | None, repo_root: Path) -> Path:
    """The private folder: outside the repository, and on a drive that is there."""
    remembered = saved_config(repo_root)
    default = repo_root.parent / "aurafarm-private" if remembered is None else remembered.parent
    if given is None:
        talk.say("Your settings, secrets and inventory go into one private folder, outside the")
        talk.say("program's folder. If you saved secret files before, name the folder that")
        talk.say("contains the folder 'secrets'.")
    while True:
        if given is not None:
            path = given
        else:
            path = Path(talk.ask(f"Private folder [{default}]: ").strip("\"'") or default)
        path = path.expanduser().resolve()
        if path.name.lower() == "secrets" and path.is_dir():
            path = path.parent
        if path.is_relative_to(repo_root.resolve()):
            problem = "This is inside the program's folder, where a commit could publish it."
        elif not Path(path.anchor).exists():
            problem = f"The drive {path.anchor} is not there."
        elif path.exists() and not path.is_dir():
            problem = "This is a file, not a folder."
        else:
            problem = None
        if problem is None:
            repo = _inside_git(path)
            if repo is None:
                return path
            problem = f"This is inside the Git repository {repo}: a commit could publish it."
            if given is None:
                talk.say(problem)
                answer = talk.ask("Use it anyway? [y/N] ").lower()
                if answer in ("y", "yes"):
                    return path
                continue
        if given is not None:
            raise SetupError(f"{path}: {problem} Choose another private folder.")
        talk.say(f"{problem} Choose another one.")


def _settings(private: Path, repo_root: Path) -> Settings:
    """The settings of ``private``, or what they will be once setup has written them."""
    env = {"AURAFARM_ROOT": str(repo_root)}
    config = private / CONFIG_FILE
    if config.exists():
        settings = load_settings({**env, CONFIG_VAR: str(config)})
        if settings.mode != "live":
            raise SetupError(f"{config}: change the line with mode to  mode: live")
        return settings
    values = yaml.safe_load(files.SETTINGS_TEXT)
    paths = {key: private / value for key, value in values.items() if key.endswith("_dir")}
    return Settings(repo_root=repo_root, **{**values, **paths})


def run(
    args: argparse.Namespace,
    env: Mapping[str, str] | None = None,
    *,
    talk: Terminal | None = None,
    make_transport: MakeTransport = network_transport,
    repo_root: Path | None = None,
) -> int:
    """Run the ``setup`` command and return the exit code."""
    talk = talk if talk is not None else Terminal()
    env = os.environ if env is None else env
    repo_root = repo_root if repo_root is not None else Settings().repo_root
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # names of machines may not fit the code page
            stream.reconfigure(errors="replace")
    if args.if_needed:
        ready = with_saved_config(env, repo_root)
        config = ready.get(CONFIG_VAR)
        named = args.private_folder
        moved = config and named is not None and named.resolve() != Path(config).parent.resolve()
        if moved:
            return run(
                argparse.Namespace(private_folder=named, if_needed=False),
                env,
                talk=talk,
                make_transport=make_transport,
                repo_root=repo_root,
            )
        if config and not Path(config).exists():
            print(
                f"error: {config} is not there. Connect that drive, or run "
                ".\\start-aurafarm.ps1 -Setup to choose a folder again.",
                file=sys.stderr,
            )
            return 1
        if config or ready.get("AURAFARM_MODE") or ready.get("AURAFARM_INVENTORY"):
            return 0
    wizard: Wizard | None = None

    def ending() -> str:
        if wizard is None or not wizard.writing:
            return "Nothing was written."
        return "Your settings are only partly written. Run setup again: it goes on from there."

    try:
        talk.say("AuraFarm setup. It only reads from your services. Ctrl+C stops it at any time.\n")
        private = _ask_private(talk, args.private_folder, repo_root)
        talk.say(f"Private folder: {private}")
        settings = _settings(private, repo_root)
        if env.get("AURAFARM_PORT", "").isdecimal():  # where a running hub is
            settings = settings.model_copy(update={"port": int(env["AURAFARM_PORT"])})
        wizard = Wizard(talk, settings, private, env, make_transport)
        if not wizard.run(repo_root):
            talk.say("Nothing was written.")
            return 1
    except (EOFError, KeyboardInterrupt):
        print(f"\nStopped. {ending()}", file=sys.stderr)
        return 1
    except OSError as exc:
        text = f"{exc.strerror or type(exc).__name__}: {exc.filename}"
        print(f"error: {text}\n{ending()}", file=sys.stderr)
        return 1
    except (SetupError, ValueError) as exc:
        text = problem_text(exc) if isinstance(exc, ValueError) else str(exc)
        print(f"error: {text}\n{ending()}", file=sys.stderr)
        return 1
    known = {CONFIG_VAR, *ENV_VARS.values()}
    by_hand = sorted(name for name in env if name in known or name.startswith(ENV_PREFIX))
    if by_hand:
        names = ", ".join(by_hand)
        talk.say(f"\nNote: set in this terminal, and will win over what setup wrote: {names}")
    if not args.if_needed:
        talk.say("\nIf AuraFarm is running, stop it (Ctrl+C) and start it again to see the change.")
    return 0
