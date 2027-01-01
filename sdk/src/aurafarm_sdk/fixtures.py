"""Recorded HTTP fixtures: replay transport, redaction and recording.

Agents and CI have no lab access, so adapters are tested on responses the
owner records from the real lab. This module owns the fixture file format
(one JSON file per request), replays those responses through httpx without
opening a connection, and redacts secret values before anything is written.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from .http import get_json

#: Replacement written by redaction and required by the fixture guard.
REDACTED = "<redacted>"

#: Key fragments that always mark a value as sensitive.
SENSITIVE_KEY_PARTS = (
    "token",
    "secret",
    "password",
    "passwd",
    "apikey",
    "api_key",
    "cookie",
)


def is_sensitive_key(name: str, keys: Iterable[str] = ()) -> bool:
    """Return whether ``name`` is a sensitive key.

    A key is sensitive when its lower-cased name is one of ``keys`` or
    contains a sensitive fragment such as ``token`` or ``api_key``, so longer
    names like ``x_api_key`` are caught too.
    """
    lowered = name.lower()
    if lowered in {key.lower() for key in keys}:
        return True
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


#: User info in a URL. A password may hold ``@`` or ``/``, so everything up to the
#: last ``@`` of the word goes, unless the part after the first ``:`` is a port.
_USERINFO_RE = re.compile(
    r"(://)((?:[^\s/?#@:]*:(?!\d+(?:[/?#]|$))\S*|[^\s/?#]+))(@)"
    r"|(%3A%2F%2F)([^\s&]*)(%40)",
    re.IGNORECASE,
)
#: User info that says nothing: Frigate's own mask and this module's.
_MASKED_USERINFO = frozenset({"*:*", REDACTED})
#: ``name=value``, also inside a percent-encoded URL.
_PAIR_RE = re.compile(
    r"(?:(?<![\w%.-])|(?<=%3F)|(?<=%26))([\w.-]+)(=|%3D)([^&\s\"']*)", re.IGNORECASE
)
#: Query names that carry a secret, next to the sensitive key fragments.
_SECRET_QUERY_NAMES = frozenset({"authsig", "sig", "key", "pass", "pwd", "auth"})
_JWT_RE = re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]*")


def _redact_userinfo(match: re.Match[str]) -> str:
    start, info, end = (part for part in match.groups() if part is not None)
    return match[0] if info in _MASKED_USERINFO else f"{start}{REDACTED}{end}"


def _redact_pair(match: re.Match[str]) -> str:
    name, equals, value = match.groups()
    plain = name.lower().replace("-", "_")
    if plain in _SECRET_QUERY_NAMES or "signature" in plain or is_sensitive_key(plain):
        return f"{name}{equals}{REDACTED}" if value else match[0]
    return f"{name}{equals}{_PAIR_RE.sub(_redact_pair, value)}"


def redact_text(text: str) -> str:
    """Return ``text`` without URL user info, secret query values and JSON web tokens.

    The rule looks at the value only, so it finds a signed or password-carrying
    URL under any key. Text without such a part comes back unchanged.
    """
    text = _USERINFO_RE.sub(_redact_userinfo, text)
    return _JWT_RE.sub(REDACTED, _PAIR_RE.sub(_redact_pair, text))


def fixture_filename(
    method: str,
    path: str,
    query: Mapping[str, str] | None = None,
) -> str:
    """Return the fixture file name for a request.

    ``<method>_<path>`` is lower-cased, ``/`` becomes ``_`` and any other
    character outside ``[a-z0-9_-]`` becomes ``-``. A query adds
    ``__<first 8 hex of sha1(urlencode(sorted(query.items())))>`` so two
    queries on the same path get different files.
    """
    stem = f"{method}_{path}".lower().replace("/", "_")
    stem = re.sub(r"[^a-z0-9_-]", "-", stem)
    pairs = sorted((query or {}).items())
    if pairs:
        digest = hashlib.sha1(urlencode(pairs).encode("utf-8")).hexdigest()[:8]
        stem = f"{stem}__{digest}"
    return f"{stem}.json"


def redact_json(
    data: Any,
    *,
    keys: Iterable[str],
    values: Iterable[str],
) -> Any:
    """Return a copy of ``data`` with sensitive values replaced.

    The value of every key that is sensitive (see :func:`is_sensitive_key`)
    becomes ``"<redacted>"``, as does every occurrence of one of ``values``
    (4+ characters) inside a string, and what :func:`redact_text` finds in any
    string. Nested dicts and lists are copied, other data is left unchanged.
    """
    extra_keys = {key.lower() for key in keys}
    secrets = [value for value in values if isinstance(value, str) and len(value) >= 4]

    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: (REDACTED if is_sensitive_key(key, extra_keys) else redact(item))
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, str):
            for secret in secrets:
                if secret in value:
                    value = value.replace(secret, REDACTED)
            return redact_text(value)
        return value

    return redact(data)


def _load_fixture(path: Path) -> tuple[str, str, tuple[tuple[str, str], ...], int, Any]:
    fixture = json.loads(path.read_text(encoding="utf-8"))
    query = tuple(sorted(dict(fixture.get("query", {})).items()))
    return (
        str(fixture["method"]).upper(),
        str(fixture["path"]),
        query,
        int(fixture["status"]),
        (fixture["body"]),
    )


class ReplayTransport(httpx.AsyncBaseTransport):
    """Answer HTTP requests from recorded fixture files, never from a network.

    A request matches a fixture by method, path and query. An unmatched
    request gets status 599 with ``{"error": "no fixture"}`` and is recorded
    in :attr:`unmatched`.
    """

    def __init__(self, fixture_dir: Path | str) -> None:
        self.fixture_dir = Path(fixture_dir)
        self.unmatched: list[str] = []
        self._fixtures: dict[tuple[str, str, tuple[tuple[str, str], ...]], tuple[int, Any]] = {}
        for path in sorted(self.fixture_dir.glob("*.json")):
            method, fixture_path, query, status, body = _load_fixture(path)
            self._fixtures[(method, fixture_path, query)] = (status, body)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        query = tuple(sorted(request.url.params.items()))
        key = (request.method.upper(), request.url.path, query)
        fixture = self._fixtures.get(key)
        if fixture is not None:
            status, body = fixture
            return httpx.Response(status, json=body, request=request)

        self.unmatched.append(f"{request.method.upper()} {request.url.path}")
        return httpx.Response(599, json={"error": "no fixture"}, request=request)


async def record(
    client: httpx.AsyncClient,
    requests: Iterable[tuple[str, Mapping[str, str]]],
    out_dir: Path,
    *,
    keys: Iterable[str],
    values: Iterable[str],
) -> list[Path]:
    """GET each ``(path, params)`` and write one redacted fixture file each."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for path, params in requests:
        body = await get_json(client, path, params=params)
        fixture = {
            "method": "GET",
            "path": path,
            "query": dict(params),
            "status": 200,
            "body": redact_json(body, keys=keys, values=values),
        }
        target = out_dir / fixture_filename("GET", path, params)
        target.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
        written.append(target)
    return written
