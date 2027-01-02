"""Hub settings, loaded from a settings file and environment variables."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from typing import Any

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from aurafarm_hub.logs.networks import parse_allowed

#: Environment variable names for each settings field.
ENV_VARS: dict[str, str] = {
    "host": "AURAFARM_HOST",
    "port": "AURAFARM_PORT",
    "mode": "AURAFARM_MODE",
    "repo_root": "AURAFARM_ROOT",
    "inventory_dir": "AURAFARM_INVENTORY",
    "adapters_dir": "AURAFARM_ADAPTERS",
    "runbooks_dir": "AURAFARM_RUNBOOKS",
    "data_dir": "AURAFARM_DATA",
    "secrets_dir": "AURAFARM_SECRETS",
    "db_path": "AURAFARM_DB",
    "poll_seconds": "AURAFARM_POLL_SECONDS",
    "auth": "AURAFARM_AUTH",
    "public_origin": "AURAFARM_PUBLIC_ORIGIN",
    "ui_dir": "AURAFARM_UI",
    "backup_max_age_days": "AURAFARM_BACKUP_MAX_AGE_DAYS",
    "syslog": "AURAFARM_SYSLOG",
    "syslog_allow": "AURAFARM_SYSLOG_ALLOW",
    "log_days": "AURAFARM_LOG_DAYS",
    "log_rows": "AURAFARM_LOG_ROWS",
}

#: Names the settings file (docs/architecture/first-run-spec.md section 2).
CONFIG_VAR = "AURAFARM_CONFIG"
#: The settings file that setup writes into the private folder.
CONFIG_FILE = "aurafarm.yaml"
#: Fields a settings file may not set.
_ENV_ONLY = frozenset({"repo_root", "auth"})
_PATH_FIELDS = frozenset(
    {"inventory_dir", "adapters_dir", "data_dir", "secrets_dir", "db_path", "ui_dir"}
)

#: Names that always mean this machine, as a bind address or a ``Host``.
LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_PUBLIC_ORIGIN_RE = re.compile(rf"https://{_LABEL}(?:\.{_LABEL})*(?::(?P<port>[1-9][0-9]{{0,4}}))?")

_LISTEN_RE = re.compile(r"(?:\[(?P<v6>[^\]]+)\]|(?P<v4>[0-9.]+)):(?P<port>[0-9]{1,5})")


def _default_repo_root() -> Path:
    """Return the repository root, resolved from this module's location."""
    return Path(__file__).resolve().parents[3]


def _split_listen(value: str) -> tuple[str, int]:
    """Read ``10.0.0.5:5514`` or ``[::]:5514``."""
    match = _LISTEN_RE.fullmatch(value)
    if match is not None and int(match["port"]) <= 65535:
        try:
            address = IPv6Address(match["v6"]) if match["v6"] else IPv4Address(match["v4"])
        except ValueError:
            pass
        else:
            return str(address), int(match["port"])
    raise ValueError("syslog must be an address and a port, such as 10.0.0.5:5514 or [::]:5514")


class Settings(BaseModel):
    """Runtime configuration for the hub."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    host: str = "127.0.0.1"
    port: int = Field(default=8470, ge=1, le=65535)
    mode: str = "demo"
    repo_root: Path = Field(default_factory=_default_repo_root)
    inventory_dir: Path = Field(default_factory=lambda: _default_repo_root() / "inventory" / "demo")
    adapters_dir: Path = Field(default_factory=lambda: _default_repo_root() / "adapters")
    runbooks_dir: Path = Field(default_factory=lambda: _default_repo_root() / "runbooks")
    data_dir: Path = Field(default_factory=lambda: _default_repo_root() / "data")
    secrets_dir: Path = Field(default_factory=lambda: _default_repo_root() / "data" / "secrets")
    db_path: Path = Field(default_factory=lambda: _default_repo_root() / "data" / "aurafarm.db")
    poll_seconds: int = Field(default=60, ge=0)
    auth: str = "on"
    public_origin: str | None = None
    ui_dir: Path = Field(default_factory=lambda: _default_repo_root() / "ui" / "dist")
    #: A guest whose last good backup is older than this counts as old.
    backup_max_age_days: float = Field(default=8, ge=0.5, le=366)
    #: Where to listen for syslog, ``address:port``; ``None`` keeps the receiver off.
    syslog: str | None = None
    #: Senders besides the inventory's hosts: addresses or networks, comma separated.
    syslog_allow: str = ""
    log_days: int = Field(default=14, ge=1, le=365)
    log_rows: int = Field(default=200_000, ge=1000, le=1_000_000)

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

    @field_validator("syslog")
    @classmethod
    def _validate_syslog(cls, value: str | None) -> str | None:
        if value is not None:
            _split_listen(value)
        return value

    @field_validator("syslog_allow")
    @classmethod
    def _validate_syslog_allow(cls, value: str) -> str:
        parse_allowed(value)
        return value

    @property
    def syslog_listen(self) -> tuple[str, int] | None:
        """Address and port of the syslog receiver, or ``None`` when it is off."""
        return None if self.syslog is None else _split_listen(self.syslog)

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
        values.setdefault("runbooks_dir", root / "runbooks")
        values.setdefault("data_dir", root / "data")
        values.setdefault("secrets_dir", Path(values["data_dir"]) / "secrets")
        values.setdefault("db_path", Path(values["data_dir"]) / "aurafarm.db")
        values.setdefault("ui_dir", root / "ui" / "dist")
        return values


def saved_config_pointer(repo_root: Path | None = None) -> Path:
    """The file in which setup remembers where this clone's settings file is."""
    return (repo_root or _default_repo_root()) / "data" / "private-folder.txt"


def saved_config(repo_root: Path | None = None) -> Path | None:
    """The settings file that setup remembered, whether or not it still exists."""
    try:
        text = saved_config_pointer(repo_root).read_text(encoding="utf-8").strip()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return Path(text) if text else None


def with_saved_config(env: Mapping[str, str], repo_root: Path | None = None) -> Mapping[str, str]:
    """Add the remembered settings file to ``env``, unless ``env`` configures the hub by hand."""
    if any(name in env for name in (CONFIG_VAR, "AURAFARM_MODE", "AURAFARM_INVENTORY")):
        return env
    path = saved_config(repo_root)
    return env if path is None else {**env, CONFIG_VAR: str(path)}


def _read_config(path: Path) -> dict[str, Any]:
    """Read a settings file; its relative paths count from its own folder."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ValueError(f"{path}: this settings file does not exist; run setup again") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path}: cannot read it: {type(exc).__name__}") from None
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = "" if mark is None else f" in line {mark.line + 1}"
        raise ValueError(f"{path}: not valid YAML{where}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected lines like 'port: 8470'")
    allowed = ENV_VARS.keys() - _ENV_ONLY
    for key, value in data.items():
        if key not in allowed:
            raise ValueError(
                f"{path}: unknown setting {key!r}; known: {', '.join(sorted(allowed))}"
            )
        if key in _PATH_FIELDS:
            if not isinstance(value, str) or not value:
                raise ValueError(f"{path}: {key} must be a path")
            data[key] = path.parent / value
    return data


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build settings from environment variables and the file ``AURAFARM_CONFIG`` names.

    ``env`` defaults to ``os.environ``. A variable wins over the file. Only values that
    are present are passed through, so the model defaults still apply. Nothing is created
    on disk (in particular ``data_dir`` is not created here).
    """
    source = os.environ if env is None else env
    config = source.get(CONFIG_VAR)
    values = _read_config(Path(config)) if config else {}
    values |= {field: source[name] for field, name in ENV_VARS.items() if name in source}
    settings = Settings(**values)
    if settings.mode == "live" and "inventory_dir" not in values:
        raise ValueError("live mode needs AURAFARM_INVENTORY")
    return settings


def problem_text(exc: ValueError) -> str:
    """One line for a bad setting, without the value that was given."""
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}".removeprefix(": ")
            for error in exc.errors()
        )
    return str(exc)
