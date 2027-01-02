"""Read the runbook files. A bad file becomes an error entry; the others still load."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .models import Runbook

MAX_BYTES = 64 * 1024
#: Listed before the others.
MAIN_RUNBOOK = "cant-reach-service"

_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_logger = logging.getLogger("aurafarm_hub.runbooks")


class _Loader(yaml.SafeLoader):
    """Refuses a field that is written twice; YAML would silently keep the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[str] = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if key.value in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"the field '{key.value[:40]}' is there twice", key.start_mark
                    )
                seen.add(key.value)
        return super().construct_mapping(node, deep)


class _FileProblem(ValueError):
    """Why one file is left out; the message is safe to show."""


@dataclass(frozen=True)
class FileError:
    """A file that was left out, and why."""

    file: str
    message: str


@dataclass(frozen=True)
class Library:
    """The runbooks by id, in the order of the list, and the files left out."""

    runbooks: Mapping[str, Runbook] = field(default_factory=dict)
    errors: tuple[FileError, ...] = ()


def _explain(exc: ValidationError) -> str:
    """The first problem as ``<field>: <message>``, with the steps counted from 1."""
    errors = exc.errors(include_url=False, include_input=False)
    first = errors[0]
    parts = [str(part) for part in first["loc"]]
    if parts[0:1] == ["steps"] and len(parts) > 1 and isinstance(first["loc"][1], int):
        parts[0:2] = [f"step {first['loc'][1] + 1}"]
    place = ".".join(parts)
    message = "unknown field" if first["type"] == "extra_forbidden" else first["msg"]
    message = message.removeprefix("Value error, ")
    more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
    return f"{place}: {message}{more}" if place else f"{message}{more}"


def _read(path: Path) -> Runbook:
    if path.suffix != ".yaml":
        raise _FileProblem("the file name must end in .yaml")
    if _ID_RE.fullmatch(path.stem) is None:
        raise _FileProblem("the file name may only have small letters, digits and '-' (up to 40)")
    try:
        with path.open("rb") as file:
            raw = file.read(MAX_BYTES + 1)
    except OSError:
        raise _FileProblem("the file cannot be read") from None
    if len(raw) > MAX_BYTES:
        raise _FileProblem(f"the file is larger than {MAX_BYTES // 1024} KiB")
    try:
        data = yaml.load(raw.decode("utf-8-sig"), _Loader)
    except UnicodeDecodeError:
        raise _FileProblem("the file is not UTF-8 text") from None
    except yaml.MarkedYAMLError as exc:
        where = f" in line {exc.problem_mark.line + 1}" if exc.problem_mark else ""
        raise _FileProblem(f"not valid YAML{where}: {exc.problem or 'cannot be read'}") from None
    except Exception:
        # PyYAML also lets plain errors out: ValueError for the date 2027-13-45,
        # AttributeError for a wrong tag, RecursionError for deep nesting.
        raise _FileProblem("not valid YAML") from None
    if not isinstance(data, dict):
        raise _FileProblem("expected a mapping with title, summary, finish and steps")
    if not all(isinstance(key, str) for key in data):
        raise _FileProblem("the field names must be plain text")
    if "id" in data:
        raise _FileProblem("id: unknown field; the file name is the id")
    try:
        return Runbook.model_validate({**data, "id": path.stem})
    except ValidationError as exc:
        raise _FileProblem(_explain(exc)) from None


def load_runbooks(directory: Path) -> Library:
    """Load every runbook in ``directory``; never raises because of a file."""
    found: list[Runbook] = []
    errors: list[FileError] = []
    try:
        paths = sorted(
            path for path in directory.iterdir() if path.suffix.lower() in {".yaml", ".yml"}
        )
    except OSError:
        paths = []
        errors.append(FileError(directory.name, "the runbooks folder cannot be read"))
    for path in paths:
        try:
            found.append(_read(path))
        except _FileProblem as exc:
            errors.append(FileError(path.name, str(exc)))
    for error in errors:
        _logger.warning("runbook left out: %s: %s", error.file, error.message)
    found.sort(key=lambda item: (item.id != MAIN_RUNBOOK, item.title.lower(), item.id))
    return Library({item.id: item for item in found}, tuple(errors))
