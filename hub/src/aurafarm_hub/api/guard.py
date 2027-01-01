"""The guard every write passes while the hub has no login.

See ``docs/decisions/local-writes.md``. It is an application-wide dependency, so
a new API route is covered without opting in (mounted sub-apps would not be).
"""

from __future__ import annotations

import re
from ipaddress import IPv6Address, ip_address
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from aurafarm_hub.auth.cookies import is_public
from aurafarm_hub.config import LOOPBACK_NAMES

#: Methods that change nothing.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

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


def _loopback_peer(request: Request) -> bool:
    """Whether the connection itself comes from this machine, however it was started."""
    if request.client is None:
        return False
    try:
        address = ip_address(request.client.host)
    except ValueError:
        return False
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def check_write(request: Request) -> None:
    """Refuse a write (403) unless it is JSON from a local page or from ``public_origin``."""
    settings = request.app.state.settings
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    origin = request.headers.get("origin")
    if content_type != "application/json":
        reason = "writes need Content-Type application/json"
    elif is_public(request):
        if origin == settings.public_origin:
            return
        reason = "writes need the Origin of the public address"
    elif settings.host not in LOOPBACK_NAMES:
        reason = "writes need the public address, or a hub bound to a loopback address"
    elif not _loopback_peer(request):
        reason = "writes need a client on this machine"
    elif not _loopback_host(request.headers.get("host", "")):
        reason = "writes need a loopback Host"
    elif origin is not None and not _loopback_origin(origin):
        reason = "writes need a loopback Origin"
    else:
        return
    raise HTTPException(status_code=403, detail=reason)


def write_guard(request: Request) -> None:
    """Refuse a write that fails the request checks."""
    if request.method not in SAFE_METHODS:
        check_write(request)
