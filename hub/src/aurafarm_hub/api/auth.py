"""Sign in, sign out, who am I, and a change of one's own password.

See ``docs/architecture/auth-spec.md`` section 5.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from aurafarm_hub.api.password_work import check_password, client_name, hash_new_password
from aurafarm_hub.auth.cookies import clear_token, read_token, set_token
from aurafarm_hub.auth.identity import identify, login_is_on, login_store
from aurafarm_hub.auth.log import log_event
from aurafarm_hub.auth.passwords import DUMMY_HASH, check_length, normalize_password
from aurafarm_hub.store import Role, StoreError

router = APIRouter()
_logger = logging.getLogger("aurafarm_hub.app")

#: The 503 when the database is locked for too long or broken.
STORE_FAILED = "the database did not answer, try again"

#: Longest name or password looked at, counted after normalising the password.
TYPED_LENGTH = 256


def _typed_password(value: str) -> str:
    password = normalize_password(value)
    if len(password) > TYPED_LENGTH:
        raise ValueError(f"a password has at most {TYPED_LENGTH} characters")
    return password


def _new_password(value: str) -> str:
    password = normalize_password(value)
    check_length(password)
    return password


#: Any text: a badly formed name or password is just a wrong one. A password is longer
#: before normalising when its accents are sent as characters of their own.
Name = Annotated[str, StringConstraints(max_length=TYPED_LENGTH)]
TypedPassword = Annotated[
    str, StringConstraints(max_length=4 * TYPED_LENGTH), AfterValidator(_typed_password)
]
NewPassword = Annotated[
    str, StringConstraints(max_length=4 * TYPED_LENGTH), AfterValidator(_new_password)
]


class Login(BaseModel):
    """Body of ``POST /api/auth/login``."""

    model_config = ConfigDict(extra="forbid")

    username: Name
    password: TypedPassword


class PasswordChange(BaseModel):
    """Body of ``POST /api/auth/password``."""

    model_config = ConfigDict(extra="forbid")

    current: TypedPassword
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
    address = client_name(request)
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


@router.post("/api/auth/logout", response_model=None)
def logout(request: Request, response: Response) -> dict[str, Any] | JSONResponse:
    """End the session the request carries, if any. The browser forgets it in any case."""
    if request.app.state.settings.auth == "on":
        store = login_store(request)
        token = read_token(request)
        try:
            user = None if token is None else store.end_session(token)
        except StoreError as exc:
            # The same line as for every other route; it is caught here to clear the cookie.
            _logger.warning("sign-out: %s", exc, exc_info=exc)
            failed = JSONResponse({"detail": STORE_FAILED}, status_code=503)
            clear_token(request, failed)
            return failed
        if user is not None:
            log_event("sign-out", user.username, client_name(request))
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
    log_event(event, user.username, client_name(request))
    if not changed:
        raise HTTPException(status_code=403, detail="wrong password")
    return {"user": _user(user.username, user.role)}
