"""The guard every request passes: request checks, then session, then role.

See ``docs/architecture/auth-spec.md`` section 4. It is an application-wide dependency,
so a new API route is closed without opting in (mounted sub-apps would not be).
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from aurafarm_hub.auth.addresses import client_address, forwarded_addresses
from aurafarm_hub.auth.cookies import is_public
from aurafarm_hub.auth.identity import identify
from aurafarm_hub.config import LOOPBACK_NAMES

#: Methods that change nothing.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: The only routes that answer without a session.
PUBLIC_ROUTES = frozenset(
    {
        ("GET", "/api/health"),
        ("GET", "/api/status"),
        ("GET", "/api/auth/session"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
    }
)
#: The only write, besides the public ones, that a viewer may do.
OWN_PASSWORD = ("POST", "/api/auth/password")
#: Reads for admins only, with everything below them.
ADMIN_READS = ("/api/users", "/api/logs")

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
    address = client_address(request)
    return address is not None and address.is_loopback


def check_write(request: Request) -> None:
    """Refuse a write (403) unless it is JSON from a local page or from ``public_origin``."""
    settings = request.app.state.settings
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    origin = request.headers.get("origin")
    if content_type != "application/json":
        reason = "writes need Content-Type application/json"
    elif is_public(request):
        if origin != settings.public_origin:
            reason = "writes need the Origin of the public address"
        elif not (forwarded := forwarded_addresses(request)):
            # The hub speaks no TLS, so a proxy is in between. Without this header all its
            # users would share one address, and one of them could lock out the others.
            reason = "the proxy must send X-Forwarded-For"
        elif (client := client_address(request)) is None or client not in forwarded:
            # uvicorn puts the client named by a proxy it trusts on the request. Any other
            # address is the proxy's own, which again all its users would share.
            reason = "the hub does not trust this proxy: set FORWARDED_ALLOW_IPS to its address"
        else:
            return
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


def _needs_admin(method: str, path: str) -> bool:
    if method in SAFE_METHODS:
        return any(path == read or path.startswith(read + "/") for read in ADMIN_READS)
    return (method, path) != OWN_PASSWORD


def guard(request: Request) -> None:
    """Let a request through, with who sent it on ``request.state.user``, or refuse it."""
    route = (request.method, request.scope["path"])
    request.state.user = None
    if request.method not in SAFE_METHODS:
        check_write(request)
    if route in PUBLIC_ROUTES:
        return
    user = identify(request)
    if user is None:
        raise HTTPException(status_code=401, detail="sign in")
    if user.role != "admin" and _needs_admin(*route):
        raise HTTPException(status_code=403, detail="admin only")
    request.state.user = user
