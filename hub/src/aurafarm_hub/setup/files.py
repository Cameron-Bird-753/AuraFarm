"""The private folder's files: text edits that keep what the person wrote, and the writing.

See ``docs/architecture/first-run-spec.md`` sections 1, 2 and 4.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from aurafarm_hub.inventory.loader import HOST_FILE, SERVICE_FILE, VLAN_FILE
from aurafarm_hub.registry import INSTANCES_FILE

MEMORY_FILE = "setup-memory.yaml"
BACKUPS = "inventory-backups"

SETTINGS_TEXT = """\
# AuraFarm settings, made by setup and yours to change. Paths count from this folder.
# Never put a secret here: secrets are files in the secrets folder.
# An environment variable such as AURAFARM_PORT wins over this file.
mode: live
port: 8470
inventory_dir: inventory
data_dir: data
secrets_dir: secrets
"""

#: What a new inventory file starts with. Setup only ever adds below it.
HEADERS = {
    HOST_FILE: """\
# Your machines. Setup adds to this file and never changes what is here: edit it freely.
# Home Assistant and Frigate got a host of their own, because they do not say where they run.
# If one is a virtual machine, change the host of its service to that machine's host.
# To add an address:
#   addresses:
#     - ip: 192.168.1.10
""",
    SERVICE_FILE: """\
# Your services. Setup adds to this file and never changes what is here: edit it freely.
# You can add to a service, for the map and the checks:
#   url: https://media.example.com
#   ports: [8096]
#   depends_on: [dns]        # ids of other services
""",
    VLAN_FILE: """\
# Your VLANs, if you want them on the map. Setup cannot see them. Example:
# - id: servers
#   name: Servers
#   vid: 20
#   subnets: [192.168.20.0/24]
# Then give a host address the line  vlan: servers
""",
    INSTANCES_FILE: """\
# The services AuraFarm reads. Tokens and passwords are files in the secrets folder, not here.
""",
}


class FileError(ValueError):
    """A file cannot be changed without losing what the person wrote."""


def read_text(path: Path) -> str:
    """The file with its own line ends, or ``""`` when there is none."""
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError:
        raise FileError(f"{path.name}: this file is not UTF-8 text; save it as UTF-8") from None


def _load_list(name: str, text: str) -> list[Any]:
    data = yaml.safe_load(text)
    if data is None:
        return []
    if not isinstance(data, list):
        raise FileError(f"{name}: expected a list of items")
    return data


def _dump(value: Any) -> str:
    return yaml.safe_dump(value, sort_keys=False, allow_unicode=True, width=10_000)


def _checked(name: str, text: str, expected: list[Any]) -> str:
    """Return ``text`` if it really means ``expected``; the edit went wrong otherwise."""
    try:
        if yaml.safe_load(text) == expected:
            return text
    except yaml.YAMLError:
        pass
    raise FileError(
        f"{name}: setup cannot add to this file the way it is written. Write it as one "
        "'- id: ...' block per item, as in the inventory folders of the repository."
    )


def append_items(name: str, text: str, items: list[dict[str, Any]]) -> str:
    """Add ``items`` at the end of the YAML list in ``text``; everything before it stays."""
    if not items:
        return text
    old = _load_list(name, text)
    newline = "\r\n" if "\r\n" in text else "\n"
    first = re.search(r"(?m)^( *)-(?=\s)", text) if old else None
    body = textwrap.indent(_dump(items), first[1] if first else "")
    if not old:
        text = re.sub(r"(?m)^\s*\[\s*\][ \t]*$", "", text)  # a list written as []
    start = text.rstrip()
    joined = (start + newline if start else "") + body.replace("\n", newline)
    return _checked(name, joined, [*old, *items])


def _find(node: yaml.Node | None, key: str) -> tuple[yaml.Node, yaml.Node] | None:
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            if key_node.value == key:
                return key_node, value_node
    return None


def change_http(text: str, adapter: str, instance: str, http: dict[str, Any]) -> str:
    """Give one instance another ``http`` block; only its own changed lines are touched.

    A key that is ``None`` is taken out.
    """
    old = _load_list(INSTANCES_FILE, text)
    expected = _load_list(INSTANCES_FILE, text)
    places = [
        index
        for index, item in enumerate(old)
        if isinstance(item, dict)
        and (item.get("adapter"), item.get("instance")) == (adapter, instance)
    ]
    block = expected[places[0]].get("config", {}).get("http") if places else None
    if not isinstance(block, dict) or "base_url" not in block:
        raise FileError(f"{INSTANCES_FILE}: {adapter} {instance} has no address to change")
    newline = "\r\n" if "\r\n" in text else "\n"
    for key, value in http.items():
        if block.get(key) == value:
            continue
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        entry = root.value[places[0]]
        node = _find(_find(entry, "config")[1], "http")[1]
        found = _find(node, key)
        written = "" if value is None else _dump([value])[2:].rstrip("\n")
        if found is not None and value is not None:
            start, end = found[1].start_mark.index, found[1].end_mark.index
            text = text[:start] + written + text[end:]
        elif found is not None:
            start = text.rfind("\n", 0, found[0].start_mark.index) + 1
            end = text.find("\n", found[1].end_mark.index)
            text = text[:start] + (text[end + 1 :] if end >= 0 else "")
        else:
            base = _find(node, "base_url")
            end = text.find("\n", base[1].end_mark.index)
            line = f"{' ' * base[0].start_mark.column}{key}: {written}"
            if end < 0:
                text = text + newline + line
            else:
                text = text[: end + 1] + line + newline + text[end + 1 :]
        if value is None:
            block.pop(key)
        else:
            block[key] = value
    return _checked(INSTANCES_FILE, text, expected)


def _write_draft(path: Path, text: str) -> Path:
    """A new file beside ``path``, readable by its owner only where that exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(path.name + ".new")
    draft.unlink(missing_ok=True)
    handle = os.open(
        draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
    )
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(text.encode("utf-8"))
    except BaseException:
        draft.unlink(missing_ok=True)
        raise
    return draft


def write_private(path: Path, text: str) -> None:
    """Write ``text`` as UTF-8 in one step."""
    draft = _write_draft(path, text)
    try:
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)


def replace_secret(path: Path, text: str) -> Path | None:
    """Write a secret; the file it replaces stays beside it and is returned.

    Both files have the access rights of the old one. The dot in the backup's name keeps it
    from ever being read as a secret (``SECRET_NAME_PATTERN``).
    """
    if not path.exists():
        write_private(path, text)
        return None
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    old = path.with_name(f"{path.name}.old-{stamp}")
    number = 2
    while old.exists():
        old, number = path.with_name(f"{path.name}.old-{stamp}_{number}"), number + 1
    draft = _write_draft(path, text)
    try:
        if os.name == "nt":
            # The one call that gives the new file the permissions of the old one.
            done = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW(
                str(path), str(draft), str(old), 0, None, None
            )
            if not done:
                error = ctypes.WinError(ctypes.get_last_error())
                if old.exists() and not path.exists():
                    os.rename(old, path)  # it stopped half way: no secret under its name
                raise error
        else:
            os.chmod(draft, path.stat().st_mode & 0o777)
            os.link(path, old)
            os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)
    return old


def back_up(inventory_dir: Path, private: Path, now: datetime) -> Path:
    """Copy the inventory's YAML files to a new folder and return it."""
    name = now.strftime("%Y-%m-%d_%H-%M-%S")
    target = private / BACKUPS / name
    number = 2
    while target.exists():
        target, number = private / BACKUPS / f"{name}_{number}", number + 1
    target.mkdir(parents=True)
    for path in sorted(inventory_dir.glob("*.yaml")):
        shutil.copy2(path, target / path.name)
    return target


def read_memory(private: Path) -> set[str]:
    """Entity ids offered by earlier runs; an unreadable file counts as none."""
    try:
        data = yaml.safe_load(read_text(private / MEMORY_FILE))
    except (yaml.YAMLError, FileError):
        return set()
    return {item for item in data if isinstance(item, str)} if isinstance(data, list) else set()


def memory_text(offered: set[str]) -> str:
    return (
        "# What setup has offered before, so that it does not add again what you left out or\n"
        "# removed. Delete this file to be offered everything again.\n" + _dump(sorted(offered))
    )
