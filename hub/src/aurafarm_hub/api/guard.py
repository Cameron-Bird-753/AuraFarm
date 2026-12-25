"""The guard every write passes while the hub has no login.

See ``docs/decisions/local-writes.md``. It is an application-wide dependency, so
a new route is covered without opting in.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

#: Methods that change nothing.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: Names that always mean this machine.
LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})

_HOST_RE = re.compile(r"^(?:\[(?P<v6>[^\]]+)\]|(?P<name>[^:\[\]]+))(?::\d{1,5})?$")


def _loopback_host(value: str) -> bool:
    """Whether a ``Host`` header (``name[:port]``) names this machine."""
    match = _HOST_RE.fullmatch(value)
    if match is None:
        return False
    return (match["v6"] or match["name"]).lower() in LOOPBACK_NAMES


def _loopback_origin(value: str) -> bool:
    try:
        parts = urlsplit(value)
        name = parts.hostname
    except ValueError:
        return False
    return parts.scheme in {"http", "https"} and name in LOOPBACK_NAMES


def write_guard(request: Request) -> None:
    """Refuse a write (403) unless it is local JSON from a local page."""
    if request.method in SAFE_METHODS:
        return
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    origin = request.headers.get("origin")
    if request.app.state.settings.host not in LOOPBACK_NAMES:
        reason = "writes need a hub bound to a loopback address"
    elif not _loopback_host(request.headers.get("host", "")):
        reason = "writes need a loopback Host"
    elif content_type != "application/json":
        reason = "writes need Content-Type application/json"
    elif origin is not None and not _loopback_origin(origin):
        reason = "writes need a loopback Origin"
    else:
        return
    raise HTTPException(status_code=403, detail=reason)
