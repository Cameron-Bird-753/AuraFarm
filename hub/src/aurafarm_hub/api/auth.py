"""Sign in, sign out, who am I, and a change of one's own password.

See ``docs/architecture/auth-spec.md`` section 5.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from aurafarm_hub.api.password_work import check_password, client_address, hash_new_password
from aurafarm_hub.auth.cookies import clear_token, read_token, set_token
from aurafarm_hub.auth.identity import identify, login_is_on, login_store
from aurafarm_hub.auth.log import log_event
from aurafarm_hub.auth.passwords import DUMMY_HASH, MAX_LENGTH, MIN_LENGTH
from aurafarm_hub.store import Role

router = APIRouter()

#: Any text: a badly formed name or password is just a wrong one.
Typed = Annotated[str, StringConstraints(max_length=256)]
NewPassword = Annotated[str, Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)]


class Login(BaseModel):
    """Body of ``POST /api/auth/login``."""

    model_config = ConfigDict(extra="forbid")

    username: Typed
    password: Typed


class PasswordChange(BaseModel):
    """Body of ``POST /api/auth/password``."""

    model_config = ConfigDict(extra="forbid")

    current: Typed
    new: NewPassword


def _user(username: str, role: Role) -> dict[str, Any]:
    return {"username": username, "role": role}


@router.get("/api/auth/session")
def session(request: Request) -> dict[str, Any]:
    """Say whether login is on, who is signed in and whether an admin exists yet."""
    auth = request.app.state.settings.auth
    user = identify(request)
    return {
        "auth": auth,
        "user": None if user is None else _user(user.username, user.role),
        "setup_needed": auth == "on" and not login_store(request).has_enabled_admin(),
    }


@router.post("/api/auth/login", dependencies=[Depends(login_is_on)])
def login(body: Login, request: Request, response: Response) -> dict[str, Any]:
    """Check a name and password and start a session. Every failure looks the same."""
    store = login_store(request)
    address = client_address(request)
    found = store.find_user(body.username)
    known = None if found is None else found[0].username
    if found is not None and found[0].disabled:
        found = None
    # An unknown or disabled name costs one hash check too, so time tells nothing.
    stored = DUMMY_HASH if found is None else found[1]
    token = None
    if check_password(request, body.username, body.password, stored) and found is not None:
        token = store.create_session(
            found[0].id, stored, datetime.now(UTC), replaces=read_token(request)
        )
    if found is None or token is None:
        log_event("failed sign-in", known, address)
        raise HTTPException(status_code=401, detail="wrong name or password")
    log_event("sign-in", known, address)
    set_token(request, response, token)
    return {"user": _user(found[0].username, found[0].role)}


@router.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    """End the session the request carries, if any."""
    if request.app.state.settings.auth == "on":
        store = login_store(request)
        token = read_token(request)
        user = None if token is None else store.end_session(token)
        if user is not None:
            log_event("sign-out", user.username, client_address(request))
    clear_token(request, response)
    return {"user": None}


@router.post("/api/auth/password", dependencies=[Depends(login_is_on)])
def change_password(body: PasswordChange, request: Request) -> dict[str, Any]:
    """Change one's own password; the user's other sessions end."""
    store = login_store(request)
    user = request.state.user
    found = store.find_user(user.username)
    stored = DUMMY_HASH if found is None else found[1]
    changed = check_password(
        request, user.username, body.current, stored
    ) and store.change_own_password(
        user.id,
        stored,
        hash_new_password(request, body.new),
        read_token(request) or "",
        datetime.now(UTC),
    )
    event = "password changed" if changed else "wrong current password"
    log_event(event, user.username, client_address(request))
    if not changed:
        raise HTTPException(status_code=403, detail="wrong password")
    return {"user": _user(user.username, user.role)}
