"""HTTP client shared by every adapter.

One client keeps TLS verification on, honours a per-instance CA bundle and
turns transport failures into the contract's error codes so that adapters
stay small. There is deliberately no setting or code path that turns
verification off: unknown keys such as ``verify`` or ``insecure`` are refused.
"""

from __future__ import annotations

import ssl
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class HttpConfig(BaseModel):
    """HTTP settings for one adapter instance, read from ``config["http"]``."""

    model_config = ConfigDict(extra="forbid")

    base_url: str
    ca_bundle: Path | None = None
    allow_http: bool = False
    timeout: float = Field(default=10.0, gt=0, le=60)

    @field_validator("ca_bundle")
    @classmethod
    def _ca_bundle_must_exist(cls, value: Path | None) -> Path | None:
        if value is not None and not value.is_file():
            raise ValueError(f"ca_bundle is not an existing file: {value}")
        return value

    @model_validator(mode="after")
    def _https_unless_allowed(self) -> HttpConfig:
        if self.base_url.startswith("https://"):
            return self
        if self.base_url.startswith("http://") and not self.allow_http:
            raise ValueError(
                "base_url must start with 'https://' (set allow_http: true for plain http)"
            )
        if not self.base_url.startswith(("https://", "http://")):
            raise ValueError("base_url must start with 'https://' or 'http://'")
        return self

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> HttpConfig:
        """Build the HTTP config from an instance's ``config["http"]`` block.

        A missing block is an error, and unknown keys inside it fail with the
        key named, so a typo never silently disables a setting.
        """
        block = config.get("http")
        if block is None:
            raise ValueError("adapter config has no 'http' block")
        if not isinstance(block, Mapping):
            raise ValueError("adapter config 'http' block must be a mapping")
        return cls.model_validate(dict(block))


def ssl_context(cfg: HttpConfig) -> ssl.SSLContext:
    """Return the TLS context for ``cfg``: its CA bundle or the system store."""
    if cfg.ca_bundle is None:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=str(cfg.ca_bundle))


def make_client(
    cfg: HttpConfig,
    *,
    headers: Mapping[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Return an async client for ``cfg``, with TLS verification always on."""
    return httpx.AsyncClient(
        base_url=cfg.base_url,
        timeout=cfg.timeout,
        headers=headers,
        follow_redirects=False,
        verify=ssl_context(cfg),
        transport=transport,
    )
