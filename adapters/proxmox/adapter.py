"""Proxmox VE adapter: read-only, over the REST API, one API token per instance.

Every request is a GET sent through ``aurafarm_sdk.http.get_json``. The whole
adapter lives in this one file because the hub loads it by file path.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from aurafarm_sdk.http import AdapterHttpError, HttpConfig, get_json, health_from_error, make_client
from aurafarm_sdk.models import ErrorCode, Health, HealthStatus
from aurafarm_sdk.secrets import SecretReader

#: The whole Proxmox token: ``USER@REALM!TOKENID=SECRET``.
_TOKEN_RE = re.compile(r"^[^@\s]+@[^!\s]+![^=\s]+=\S+$")

_TOKEN_FORM = "api_token must have the form USER@REALM!TOKENID=SECRET"


class ProxmoxAdapter:
    """Contract v1 adapter for one Proxmox VE host."""

    adapter_id = "proxmox"

    def __init__(
        self,
        instance: str,
        config: Mapping[str, Any],
        secrets: SecretReader,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        for key in config:
            if key != "http":
                raise ValueError(f"unknown config key {key!r}: the only key is 'http'")
        self.instance = instance
        self._http = HttpConfig.from_config(config)
        self._secrets = secrets
        self._transport = transport

    def auth_headers(self) -> dict[str, str]:
        """Read the API token and return the Authorization header for Proxmox."""
        token = self._secrets.get("api_token")
        if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
            raise ValueError(_TOKEN_FORM)
        return {"Authorization": f"PVEAPIToken={token}"}

    async def health(self) -> Health:
        """Check the token, the version and the nodes; never raises for these cases."""
        try:
            headers = self.auth_headers()
        except (LookupError, PermissionError):
            return _health(
                HealthStatus.DOWN, ErrorCode.AUTH_FAILED, "api_token secret is not configured"
            )
        except ValueError:
            return _health(HealthStatus.DOWN, ErrorCode.AUTH_FAILED, _TOKEN_FORM)
        try:
            async with make_client(
                self._http, headers=headers, transport=self._transport
            ) as client:
                version_data = _data(await get_json(client, "/api2/json/version"), dict)
                version = version_data.get("version")
                major = _major(version)
                if major is None:
                    return _health(
                        HealthStatus.DEGRADED,
                        ErrorCode.UNSUPPORTED_VERSION,
                        "unknown Proxmox VE version",
                    )
                short = version[:20]
                if major < 8:
                    return _health(
                        HealthStatus.DEGRADED,
                        ErrorCode.UNSUPPORTED_VERSION,
                        f"Proxmox VE {short} is not supported (needs 8 or later)",
                    )
                nodes = _data(await get_json(client, "/api2/json/nodes"), list)
        except AdapterHttpError as err:
            return health_from_error(err)
        named = [n for n in nodes if isinstance(n, dict) and isinstance(n.get("node"), str)]
        if not named:
            return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, "no nodes reported")
        offline = sorted(n["node"] for n in named if n.get("status") != "online")
        if offline:
            return _health(
                HealthStatus.DEGRADED,
                ErrorCode.DEGRADED,
                f"nodes not online: {', '.join(offline)}",
            )
        return _health(HealthStatus.UP, None, f"Proxmox VE {short}, {len(named)} node(s) online")


def _health(status: HealthStatus, reason: ErrorCode | None, detail: str) -> Health:
    return Health(status=status, reason=reason, detail=detail, checked_at=datetime.now(UTC))


def _major(version: Any) -> int | None:
    """Return the integer before the first ``.`` of a version string, else ``None``."""
    if not isinstance(version, str):
        return None
    head = version.split(".", 1)[0]
    return int(head) if head.isascii() and head.isdigit() else None


def _data(body: Any, expected_type: type) -> Any:
    """Return ``body["data"]`` when it has ``expected_type``, else raise ``degraded``."""
    if isinstance(body, dict):
        data = body.get("data")
        if isinstance(data, expected_type):
            return data
    raise AdapterHttpError(ErrorCode.DEGRADED, "unexpected response")
