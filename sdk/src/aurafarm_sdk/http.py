"""HTTP client shared by every adapter.

One client keeps TLS verification on, honours a per-instance CA bundle and
turns transport failures into the contract's error codes so that adapters
stay small. There is deliberately no setting or code path that turns
verification off: unknown keys such as ``verify`` or ``insecure`` are refused.
"""

from __future__ import annotations

import ssl
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .models import ErrorCode, Health, HealthStatus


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
        if not self.base_url.startswith(("https://", "http://")):
            raise ValueError("base_url must start with 'https://' or 'http://'")
        if self.base_url.startswith("http://") and not self.allow_http:
            raise ValueError(
                "base_url must start with 'https://' (set allow_http: true for plain http)"
            )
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
    """Return the TLS context for ``cfg``: its CA bundle or the system store.

    Python 3.13 refuses, by form alone, the CA certificates that Proxmox and older tools
    make. A CA that the person names is trusted as it is; the chain, the dates and the
    name of the server are checked as always.
    """
    if cfg.ca_bundle is None:
        return ssl.create_default_context()
    context = ssl.create_default_context(cafile=str(cfg.ca_bundle))
    context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def make_client(
    cfg: HttpConfig,
    *,
    headers: Mapping[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Return an async client for ``cfg``, with TLS verification always on.

    A proxy from the system's settings is ignored: a token goes straight to its service.
    """
    return httpx.AsyncClient(
        base_url=cfg.base_url,
        timeout=cfg.timeout,
        headers=headers,
        follow_redirects=False,
        verify=ssl_context(cfg),
        transport=transport,
        trust_env=False,
    )


class AdapterHttpError(Exception):
    """An adapter HTTP failure carrying a contract error code.

    ``detail`` is short and safe to show: an exception class name, an HTTP
    status or ``invalid JSON`` - never a URL query string, header value or
    response body, so a token can not leak through an error.
    """

    def __init__(self, code: ErrorCode, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code.value}: {detail}")


async def get_json(
    client: httpx.AsyncClient,
    path: str,
    *,
    params: Mapping[str, str] | None = None,
) -> Any:
    """GET ``path`` and return its JSON body, mapping failures to error codes."""
    try:
        response = await client.get(path, params=params)
    except httpx.TimeoutException as exc:
        raise AdapterHttpError(ErrorCode.TIMEOUT, type(exc).__name__) from None
    except httpx.TransportError as exc:
        raise AdapterHttpError(ErrorCode.UNREACHABLE, type(exc).__name__) from None

    status = response.status_code
    if status in (401, 403):
        raise AdapterHttpError(ErrorCode.AUTH_FAILED, f"HTTP {status}")
    if status == 429:
        raise AdapterHttpError(ErrorCode.RATE_LIMITED, f"HTTP {status}")
    if not 200 <= status < 300:
        raise AdapterHttpError(ErrorCode.DEGRADED, f"HTTP {status}")
    try:
        return response.json()
    except ValueError:
        raise AdapterHttpError(ErrorCode.DEGRADED, "invalid JSON") from None


#: Codes that mean the instance can not be used at all right now.
_DOWN_CODES = frozenset({ErrorCode.UNREACHABLE, ErrorCode.TIMEOUT, ErrorCode.AUTH_FAILED})


def health_from_error(err: AdapterHttpError) -> Health:
    """Return a health report for ``err``: ``down`` for access/transport failures."""
    return Health(
        status=HealthStatus.DOWN if err.code in _DOWN_CODES else HealthStatus.DEGRADED,
        reason=err.code,
        detail=err.detail,
        checked_at=datetime.now(UTC),
    )
