"""The session cookie, and which kind of request reads it.

A request is public when it names ``public_origin`` in its ``Host``, else local. Each
kind reads and writes only its own cookie name (``docs/architecture/auth-spec.md`` section 4).
"""

from __future__ import annotations

from fastapi import Request, Response

from aurafarm_hub.store.auth import ABSOLUTE_LIMIT

LOCAL_COOKIE = "aurafarm_session"
#: Browsers accept this prefix only with ``Secure``, ``Path=/`` and no ``Domain``.
PUBLIC_COOKIE = "__Host-aurafarm_session"


def is_public(request: Request) -> bool:
    """Whether the request was sent to ``public_origin``."""
    public_host = request.app.state.settings.public_host
    return public_host is not None and request.headers.get("host") == public_host


def _name(request: Request) -> str:
    return PUBLIC_COOKIE if is_public(request) else LOCAL_COOKIE


def read_token(request: Request) -> str | None:
    """The session token the request carries, if any."""
    return request.cookies.get(_name(request)) or None


def set_token(request: Request, response: Response, token: str) -> None:
    """Give the browser a session."""
    response.set_cookie(
        _name(request),
        token,
        max_age=int(ABSOLUTE_LIMIT.total_seconds()),
        path="/",
        secure=is_public(request),
        httponly=True,
        samesite="strict",
    )


def clear_token(request: Request, response: Response) -> None:
    """Make the browser forget its session."""
    response.delete_cookie(
        _name(request), path="/", secure=is_public(request), httponly=True, samesite="strict"
    )
