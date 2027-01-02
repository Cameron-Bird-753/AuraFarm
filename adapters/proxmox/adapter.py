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
from aurafarm_sdk.ids import format_id, parse_id
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus, Metric, State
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
        self._seen: dict[str, Health] = {}

    def entity_health(self, entity_id: str) -> Health | None:
        """What the last answer said about one node, guest or storage; asks nothing."""
        return self._seen.get(parse_id(entity_id)[2])

    def auth_headers(self) -> dict[str, str]:
        """Read the API token and return the Authorization header for Proxmox."""
        token = self._secrets.get("api_token")
        if (
            not isinstance(token, str)
            or not _TOKEN_RE.fullmatch(token)
            or not (token.isascii() and token.isprintable())  # else no header can carry it
        ):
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
            self._seen = {}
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

    async def _resources(self) -> list[Any]:
        """Return the ``data`` list of one ``GET /api2/json/cluster/resources``."""
        try:
            headers = self.auth_headers()
        except ValueError:
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _TOKEN_FORM) from None
        try:
            async with make_client(
                self._http, headers=headers, transport=self._transport
            ) as client:
                found = _data(await get_json(client, "/api2/json/cluster/resources"), list)
        except AdapterHttpError:
            self._seen = {}
            raise
        self._seen = {
            native_id: health
            for native_id, item in _native_items(found).items()
            if (health := _item_health(item)) is not None
        }
        return found

    async def discover(self) -> list[Entity]:
        """Return nodes, guests and storage of this instance, sorted by id."""
        items = _native_items(await self._resources())
        entities = [
            Entity(
                id=format_id(self.adapter_id, self.instance, native_id),
                kind=item.kind,
                name=item.name,
                attributes=item.attributes,
            )
            for native_id, item in items.items()
        ]
        return sorted(entities, key=lambda entity: entity.id)

    async def state(self, entity_id: str) -> State:
        """Return the observed numbers and status of one entity of this instance."""
        try:
            adapter, instance, native_id = parse_id(entity_id)
        except ValueError:
            raise KeyError(entity_id) from None
        if adapter != self.adapter_id or instance != self.instance:
            raise KeyError(entity_id)
        item = _native_items(await self._resources()).get(native_id)
        if item is None:
            raise KeyError(entity_id)
        data: dict[str, Any] = {}
        status = item.raw.get("status")
        if isinstance(status, str):
            data["status"] = status
        for key in _STATE_NUMBERS:
            value = item.raw.get(key)
            if _is_number(value):
                data[key] = value
        return State(entity_id=entity_id, data=data, observed_at=datetime.now(UTC))

    async def metrics(self) -> list[Metric]:
        """Return CPU, memory and storage use, ordered by entity id then name."""
        metrics: list[Metric] = []
        for native_id, item in _native_items(await self._resources()).items():
            entity_id = format_id(self.adapter_id, self.instance, native_id)
            status = item.raw.get("status")
            if item.kind == "storage":
                wanted = (("disk_used", "disk"), ("disk_total", "maxdisk"))
            elif (item.kind == "node" and status == "online") or (
                item.kind in ("vm", "lxc") and status == "running"
            ):
                wanted = (("cpu_usage", "cpu"), ("memory_used", "mem"))
                if item.kind == "node":
                    wanted += (("memory_total", "maxmem"),)
            else:
                continue
            for name, source in wanted:
                value = item.raw.get(source)
                if _is_number(value):
                    unit = "ratio" if name == "cpu_usage" else "bytes"
                    metrics.append(
                        Metric(name=name, value=float(value), unit=unit, entity_id=entity_id)
                    )
        return sorted(metrics, key=lambda m: (m.entity_id or "", m.name))


#: Numeric fields copied into ``State.data`` when present.
_STATE_NUMBERS = ("cpu", "mem", "maxmem", "disk", "maxdisk", "uptime")


class _Item:
    """One mapped item of ``cluster/resources``."""

    def __init__(
        self, kind: str, name: str, attributes: dict[str, Any], raw: dict[str, Any]
    ) -> None:
        self.kind = kind
        self.name = name
        self.attributes = attributes
        self.raw = raw


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _scalar(value: Any) -> str | int | float | bool | None:
    """Return ``value`` when it is a scalar, else ``None``."""
    return value if isinstance(value, str | int | float | bool) else None


def _flag(value: Any) -> bool | None:
    """Proxmox sends ``0``/``1``; return a bool, or ``None`` when missing or odd."""
    if value is None:
        return None
    try:
        return bool(int(value))
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _vmid(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def _native_items(resources: list[Any]) -> dict[str, _Item]:
    """Map ``cluster/resources`` items to native ids (spec section 3); first duplicate wins."""
    items: dict[str, _Item] = {}
    for raw in resources:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("type")
        node = _text(raw.get("node"))
        if kind == "node" and node:
            native_id = f"node/{node}"
            item = _Item(
                "node",
                node,
                {
                    "status": _scalar(raw.get("status")),
                    "cpus": _scalar(raw.get("maxcpu")),
                    "memory_bytes": _scalar(raw.get("maxmem")),
                    "uptime_s": _scalar(raw.get("uptime")),
                },
                raw,
            )
        elif kind in ("qemu", "lxc") and node and _vmid(raw.get("vmid")) is not None:
            vmid = _vmid(raw["vmid"])
            short = "vm" if kind == "qemu" else "lxc"
            native_id = f"{short}/{vmid}"
            item = _Item(
                short,
                _text(raw.get("name")) or f"{short} {vmid}",
                {
                    "node": node,
                    "vmid": vmid,
                    "status": _scalar(raw.get("status")),
                    "cpus": _scalar(raw.get("maxcpu")),
                    "memory_bytes": _scalar(raw.get("maxmem")),
                    "template": _flag(raw.get("template")),
                    "tags": _scalar(raw.get("tags")),
                },
                raw,
            )
        elif kind == "storage" and node and _text(raw.get("storage")):
            storage = raw["storage"]
            native_id = f"storage/{node}/{storage}"
            item = _Item(
                "storage",
                storage,
                {
                    "node": node,
                    "storage": storage,
                    "plugin": _scalar(raw.get("plugintype")),
                    "content": _scalar(raw.get("content")),
                    "shared": _flag(raw.get("shared")),
                    "status": _scalar(raw.get("status")),
                    "size_bytes": _scalar(raw.get("maxdisk")),
                },
                raw,
            )
        else:
            continue
        items.setdefault(native_id, item)
    return items


def _health(status: HealthStatus, reason: ErrorCode | None, detail: str) -> Health:
    return Health(status=status, reason=reason, detail=detail, checked_at=datetime.now(UTC))


def _item_health(item: _Item) -> Health | None:
    """The state Proxmox reports; ``None`` when it says ``unknown`` or nothing."""
    status = item.raw.get("status")
    if not isinstance(status, str) or status in ("", "unknown"):
        return None
    if status in ("running", "online", "available"):
        return _health(HealthStatus.UP, None, status)
    if status == "stopped":
        return _health(HealthStatus.DOWN, ErrorCode.SWITCHED_OFF, "switched off in Proxmox")
    if status == "offline":
        return _health(HealthStatus.DOWN, ErrorCode.UNREACHABLE, "offline")
    return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, status[:40])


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
