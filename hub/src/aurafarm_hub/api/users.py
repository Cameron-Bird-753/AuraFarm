"""User management, for admins (the guard sees to that). There is no delete.

See ``docs/architecture/auth-spec.md`` section 5.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, model_validator

from aurafarm_hub.api.auth import NewPassword
from aurafarm_hub.api.password_work import client_address, hash_new_password
from aurafarm_hub.auth.cookies import read_token
from aurafarm_hub.auth.identity import login_is_on, login_store
from aurafarm_hub.auth.log import log_event
from aurafarm_hub.store import LastAdminError, Role, User, UserExistsError, normalize_username

router = APIRouter(dependencies=[Depends(login_is_on)])

Username = Annotated[str, AfterValidator(normalize_username)]
#: Largest id SQLite can hold.
UserId = Annotated[int, Field(ge=1, le=2**63 - 1)]


class NewUser(BaseModel):
    """Body of ``POST /api/users``."""

    model_config = ConfigDict(extra="forbid")

    username: Username
    role: Role
    password: NewPassword


class UserPatch(BaseModel):
    """Body of ``PATCH /api/users/{id}``: only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    disabled: StrictBool | None = None
    password: NewPassword | None = None

    @model_validator(mode="after")
    def _no_nulls(self) -> UserPatch:
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("a field cannot be null")
        return self


def _log(request: Request, event: str, user: User, **details: object) -> None:
    by = request.state.user.username
    log_event(event, user.username, client_address(request), by=by, **details)


def _payload(user: User) -> dict[str, Any]:
    return user.model_dump(mode="json", exclude={"updated_at"})


@router.get("/api/users")
def list_users(request: Request) -> list[dict[str, Any]]:
    """Return every user, by name."""
    return [_payload(user) for user in login_store(request).list_users()]


@router.post("/api/users", status_code=201)
def create_user(body: NewUser, request: Request) -> dict[str, Any]:
    """Add an enabled user."""
    store = login_store(request)
    hashed = hash_new_password(request, body.password)
    try:
        user = store.create_user(body.username, body.role, hashed, datetime.now(UTC))
    except UserExistsError:
        raise HTTPException(status_code=409, detail="that name is taken") from None
    _log(request, "user added", user, role=user.role)
    return _payload(user)


@router.patch("/api/users/{user_id}")
def update_user(user_id: UserId, body: UserPatch, request: Request) -> dict[str, Any]:
    """Change a user's role, state or password; that ends the user's sessions."""
    store = login_store(request)
    hashed = None if body.password is None else hash_new_password(request, body.password)
    try:
        user = store.update_user(
            user_id,
            datetime.now(UTC),
            role=body.role,
            disabled=body.disabled,
            password_hash=hashed,
            # Setting one's own password here keeps the session too. For anyone else's
            # sessions this token matches nothing.
            keep_token=read_token(request),
        )
    except LastAdminError:
        raise HTTPException(status_code=409, detail="the last admin must stay") from None
    if user is None:
        raise HTTPException(status_code=404, detail="unknown user")
    changes: dict[str, object] = body.model_dump(exclude_unset=True, exclude={"password"})
    if hashed is not None:
        changes["password"] = "new"
    _log(request, "user changed", user, **changes)
    return _payload(user)
