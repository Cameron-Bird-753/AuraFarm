"""Who a request comes from."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

from aurafarm_hub.auth.cookies import read_token
from aurafarm_hub.store import Role, Store


class Identity(BaseModel):
    """The signed-in user, as the guard puts it on ``request.state.user``."""

    model_config = ConfigDict(frozen=True)

    id: int
    username: str
    role: Role


#: Sent by an open page that reads its data again by itself: not a use of the session.
#: A request can only give up with it that its own session lasts longer.
AUTOMATIC_HEADER = "X-AuraFarm-Automatic"

#: Everyone, while login is off (demo mode on this machine only). It has no user row.
LOCAL_ADMIN = Identity(id=0, username="local", role="admin")


def login_store(request: Request) -> Store:
    """The store with the users, or a 503: without it nobody can be let in."""
    store: Store | None = request.app.state.store
    if store is None:
        raise HTTPException(status_code=503, detail="login is unavailable")
    return store


def login_is_on(request: Request) -> None:
    """Dependency of the routes that make no sense while login is off: 409."""
    if request.app.state.settings.auth == "off":
        raise HTTPException(status_code=409, detail="login is off")


def identify(request: Request) -> Identity | None:
    """Return who sent the request, or ``None`` without a live session."""
    if request.app.state.settings.auth == "off":
        return LOCAL_ADMIN
    store = login_store(request)
    token = read_token(request)
    if token is None:
        return None
    touch = AUTOMATIC_HEADER not in request.headers
    user = store.session_user(token, datetime.now(UTC), touch=touch)
    if user is None:
        return None
    return Identity(id=user.id, username=user.username, role=user.role)
