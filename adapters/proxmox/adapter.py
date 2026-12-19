"""Proxmox VE adapter: read-only, over the REST API, one API token per instance.

Every request is a GET sent through ``aurafarm_sdk.http.get_json``. The whole
adapter lives in this one file because the hub loads it by file path.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import httpx
from aurafarm_sdk.http import AdapterHttpError, HttpConfig
from aurafarm_sdk.models import ErrorCode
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


def _data(body: Any, expected_type: type) -> Any:
    """Return ``body["data"]`` when it has ``expected_type``, else raise ``degraded``."""
    if isinstance(body, dict):
        data = body.get("data")
        if isinstance(data, expected_type):
            return data
    raise AdapterHttpError(ErrorCode.DEGRADED, "unexpected response")
