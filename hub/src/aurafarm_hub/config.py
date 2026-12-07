"""Hub settings, loaded from environment variables."""

from __future__ import annotations

import os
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
}


def _default_repo_root() -> Path:
    """Return the repository root, resolved from this module's location."""
    return Path(__file__).resolve().parents[3]


class Settings(BaseModel):
    """Runtime configuration for the hub."""

    model_config = ConfigDict(extra="forbid")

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

    @field_validator("mode")
    @classmethod
    def _validate_mode(cls, value: str) -> str:
        if value not in {"demo", "live"}:
            raise ValueError("mode must be 'demo' or 'live'")
        return value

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
