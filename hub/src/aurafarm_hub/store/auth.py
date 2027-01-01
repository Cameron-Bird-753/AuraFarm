"""User and session records, their rules and limits, used by :class:`aurafarm_hub.store.Store`.

See ``docs/architecture/auth-spec.md`` section 3.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

Role = Literal["admin", "viewer"]
ROLES: tuple[str, ...] = get_args(Role)

#: A session unused for this long is over.
IDLE_LIMIT = timedelta(days=7)
#: A session this old is over, used or not.
ABSOLUTE_LIMIT = timedelta(days=30)
#: ``last_seen_at`` is written at most this often.
TOUCH_EVERY = timedelta(minutes=5)

USER_SELECT = (
    "SELECT users.id, users.username, users.role, users.disabled, "
    "users.created_at, users.updated_at FROM users"
)

_USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,31}")


class User(BaseModel):
    """One user, without any credential."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    username: str
    role: Role
    disabled: bool
    created_at: datetime
    updated_at: datetime


def user_from_row(row: Sequence[object]) -> User:
    """Build a :class:`User` from a :data:`USER_SELECT` row."""
    return User.model_validate(dict(zip(User.model_fields, row, strict=True)))


def normalize_username(value: str) -> str:
    """The stored form of a name; ``ValueError`` (without the text) when it breaks the rules."""
    name = value.lower()
    if _USERNAME_RE.fullmatch(name) is None:
        raise ValueError(
            "a name needs 2 to 32 letters, digits, '.', '_' or '-', starting with a letter or digit"
        )
    return name


def check_role(value: str) -> None:
    """Raise ``ValueError`` unless ``value`` is a role."""
    if value not in ROLES:
        raise ValueError("a role is 'admin' or 'viewer'")


def token_hash(token: str) -> str:
    """What is stored of a session token."""
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def timestamp(moment: datetime) -> str:
    """UTC text of a fixed width, so SQL can compare it."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")
