"""Hub settings, loaded from environment variables."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Environment variable names for each settings field.
ENV_VARS: dict[str, str] = {
    "host": "AURAFARM_HOST",
    "port": "AURAFARM_PORT",
    "mode": "AURAFARM_MODE",
    "repo_root": "AURAFARM_ROOT",
    "inventory_dir": "AURAFARM_INVENTORY",
    "adapters_dir": "AURAFARM_ADAPTERS",
    "data_dir": "AURAFARM_DATA",
    "secrets_dir": "AURAFARM_SECRETS",
    "db_path": "AURAFARM_DB",
    "poll_seconds": "AURAFARM_POLL_SECONDS",
    "auth": "AURAFARM_AUTH",
    "public_origin": "AURAFARM_PUBLIC_ORIGIN",
    "backup_max_age_days": "AURAFARM_BACKUP_MAX_AGE_DAYS",
}

#: Names that always mean this machine, as a bind address or a ``Host``.
LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_PUBLIC_ORIGIN_RE = re.compile(rf"https://{_LABEL}(?:\.{_LABEL})*(?::(?P<port>[1-9][0-9]{{0,4}}))?")


def _default_repo_root() -> Path:
    """Return the repository root, resolved from this module's location."""
    return Path(__file__).resolve().parents[3]


class Settings(BaseModel):
    """Runtime configuration for the hub."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    host: str = "127.0.0.1"
    port: int = Field(default=8470, ge=1, le=65535)
    mode: str = "demo"
    repo_root: Path = Field(default_factory=_default_repo_root)
    inventory_dir: Path = Field(default_factory=lambda: _default_repo_root() / "inventory" / "demo")
    adapters_dir: Path = Field(default_factory=lambda: _default_repo_root() / "adapters")
    data_dir: Path = Field(default_factory=lambda: _default_repo_root() / "data")
    secrets_dir: Path = Field(default_factory=lambda: _default_repo_root() / "data" / "secrets")
    db_path: Path = Field(default_factory=lambda: _default_repo_root() / "data" / "aurafarm.db")
    poll_seconds: int = Field(default=60, ge=0)
    auth: str = "on"
    public_origin: str | None = None
    #: A guest whose last good backup is older than this counts as old.
    backup_max_age_days: float = Field(default=8, ge=0.5, le=366)

    @field_validator("mode")
    @classmethod
    def _validate_mode(cls, value: str) -> str:
        if value not in {"demo", "live"}:
            raise ValueError("mode must be 'demo' or 'live'")
        return value

    @field_validator("auth")
    @classmethod
    def _validate_auth(cls, value: str) -> str:
        if value not in {"on", "off"}:
            raise ValueError("auth must be 'on' or 'off'")
        return value

    @field_validator("public_origin")
    @classmethod
    def _validate_public_origin(cls, value: str | None) -> str | None:
        """Accept only what a browser would send as ``Origin``, as it is compared as text."""
        if value is None:
            return None
        match = _PUBLIC_ORIGIN_RE.fullmatch(value)
        if match is None or match["port"] == "443" or int(match["port"] or 1) > 65535:
            raise ValueError(
                "public_origin must be https://name[:port], in lower case, "
                "without a path, a trailing slash or :443"
            )
        return value

    @model_validator(mode="after")
    def _validate_auth_off(self) -> Settings:
        if self.auth == "off":
            if self.mode != "demo":
                raise ValueError("auth can only be off in demo mode")
            if self.host not in LOOPBACK_NAMES:
                raise ValueError("auth can only be off when the hub is bound to this machine")
            if self.public_origin is not None:
                raise ValueError("auth cannot be off with a public_origin")
        return self

    @property
    def public_host(self) -> str | None:
        """The ``Host`` header of a request to ``public_origin``."""
        return None if self.public_origin is None else self.public_origin.removeprefix("https://")

    @model_validator(mode="before")
    @classmethod
    def _derive_paths(cls, data: object) -> object:
        """Default the directory settings from ``repo_root`` when unset."""
        if not isinstance(data, dict):
            return data
        values = dict(data)
        root = Path(values.get("repo_root", _default_repo_root()))
        values.setdefault("repo_root", root)
        values.setdefault("inventory_dir", root / "inventory" / "demo")
        values.setdefault("adapters_dir", root / "adapters")
        values.setdefault("data_dir", root / "data")
        values.setdefault("secrets_dir", Path(values["data_dir"]) / "secrets")
        values.setdefault("db_path", Path(values["data_dir"]) / "aurafarm.db")
        return values


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build settings from environment variables.

    ``env`` defaults to ``os.environ``. Only variables that are present are
    passed through, so the model defaults still apply. Nothing is created on
    disk (in particular ``data_dir`` is not created here).
    """
    source = os.environ if env is None else env
    values = {field: source[name] for field, name in ENV_VARS.items() if name in source}
    settings = Settings(**values)
    if settings.mode == "live" and "AURAFARM_INVENTORY" not in source:
        raise ValueError("live mode needs AURAFARM_INVENTORY")
    return settings
