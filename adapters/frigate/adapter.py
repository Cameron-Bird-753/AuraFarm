"""Frigate NVR adapter: a login session, then read-only GET requests.

Frigate has no API tokens, so the adapter logs in with a user and password
(the one non-GET request it may send) and reuses the session cookie that the
HTTP client keeps. Every other request is a GET through ``get_json``. The
whole adapter lives in this one file because the hub loads it by file path.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from aurafarm_sdk.http import AdapterHttpError, HttpConfig, get_json, health_from_error, make_client
from aurafarm_sdk.ids import format_id, parse_id
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus, Metric, State
from aurafarm_sdk.secrets import SecretReader

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)")

_SECRETS_MISSING = "frigate username or password secret is not configured"


class FrigateAdapter:
    """Contract v1 adapter for one Frigate NVR."""

    adapter_id = "frigate"
    instance_entity = "server"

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
        block = config.get("http")
        base_url = block.get("base_url") if isinstance(block, Mapping) else None
        if isinstance(base_url, str) and not base_url.startswith("https://"):
            raise ValueError("frigate needs an https base_url: the login sends a password")
        self.instance = instance
        self._http = HttpConfig.from_config(config)
        self._secrets = secrets
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._logins = 0
        self._lock = asyncio.Lock()
        self._seen: dict[str, Health] = {}

    def entity_health(self, entity_id: str) -> Health | None:
        """What the last health check saw of one camera; asks nothing."""
        return self._seen.get(parse_id(entity_id)[2])

    async def aclose(self) -> None:
        """Close the HTTP client, if one was made."""
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()
        self._logins = 0

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = make_client(self._http, transport=self._transport)
        return self._client

    def _credentials(self) -> tuple[str, str]:
        try:
            username = self._secrets.get("username")
            password = self._secrets.get("password")
        except (LookupError, PermissionError):
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _SECRETS_MISSING) from None
        if not isinstance(username, str) or not isinstance(password, str):
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _SECRETS_MISSING)
        return username, password

    async def _login(self, client: httpx.AsyncClient) -> None:
        """Open a session; the cookie stays in the client's jar and is never read here."""
        username, password = self._credentials()
        try:
            response = await client.post(
                "/api/login", json={"user": username, "password": password}
            )
        except httpx.TimeoutException as exc:
            raise AdapterHttpError(ErrorCode.TIMEOUT, type(exc).__name__) from None
        except httpx.TransportError as exc:
            raise AdapterHttpError(ErrorCode.UNREACHABLE, type(exc).__name__) from None
        status = response.status_code
        if status in (400, 401, 403):
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, "login failed")
        if status == 429:
            raise AdapterHttpError(ErrorCode.RATE_LIMITED, f"HTTP {status}")
        if not 200 <= status < 300:
            raise AdapterHttpError(ErrorCode.DEGRADED, f"HTTP {status}")
        self._logins += 1

    async def _login_once(self, client: httpx.AsyncClient, seen: int) -> None:
        """Log in unless another call already did since ``seen`` logins were counted."""
        async with self._lock:
            if self._logins == seen:
                await self._login(client)

    async def _get(self, path: str, params: Mapping[str, str] | None = None) -> Any:
        """GET ``path``; log in first, and once more (then retry once) on ``auth_failed``."""
        client = self._get_client()
        if self._logins == 0:
            await self._login_once(client, 0)
        seen = self._logins
        try:
            return await get_json(client, path, params=params)
        except AdapterHttpError as err:
            if err.code is not ErrorCode.AUTH_FAILED:
                raise
        await self._login_once(client, seen)
        return await get_json(client, path, params=params)

    async def health(self) -> Health:
        """Check version, enabled cameras and their frames (spec section 3)."""
        try:
            stats = await self._get("/api/stats")
            version = _version(stats)
            if version is None:
                return _health(
                    HealthStatus.DEGRADED,
                    ErrorCode.UNSUPPORTED_VERSION,
                    "unknown Frigate version",
                )
            major, minor = version
            if (major, minor) < (0, 14):
                return _health(
                    HealthStatus.DEGRADED,
                    ErrorCode.UNSUPPORTED_VERSION,
                    f"Frigate {major}.{minor} is not supported (needs 0.14 or later)",
                )
            config = await self._get("/api/config")
        except AdapterHttpError as err:
            self._seen = {}
            return health_from_error(err)
        cameras = config.get("cameras") if isinstance(config, dict) else None
        live = _mapping(stats.get("cameras"))
        self._seen = {
            f"camera/{name}": _camera_health(cam, live.get(name))
            for name, cam in _mapping(cameras).items()
        }
        enabled = (
            [name for name, cam in cameras.items() if not _disabled(cam)]
            if isinstance(cameras, dict)
            else []
        )
        if not enabled:
            return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, "no enabled cameras")
        without = sum(1 for name in enabled if not _has_frames(live.get(name)))
        if without:
            return _health(
                HealthStatus.DEGRADED,
                ErrorCode.DEGRADED,
                f"{without} of {len(enabled)} cameras without frames",
            )
        return _health(HealthStatus.UP, None, f"Frigate {major}.{minor}, {len(enabled)} cameras")

    async def _snapshot(self) -> tuple[Any, Any, dict[str, tuple[str, str, dict[str, Any]]]]:
        """Fetch config and stats once and map them to ``{native_id: (kind, name, attributes)}``."""
        config = await self._get("/api/config")
        stats = await self._get("/api/stats")
        return config, stats, _native_items(config, stats)

    async def discover(self) -> list[Entity]:
        """Return the NVR, its cameras, detectors and storage mounts, sorted by id."""
        _, _, items = await self._snapshot()
        entities = [
            Entity(
                id=format_id(self.adapter_id, self.instance, native_id),
                kind=kind,
                name=name,
                attributes=attributes,
            )
            for native_id, (kind, name, attributes) in items.items()
        ]
        return sorted(entities, key=lambda entity: entity.id)

    async def state(self, entity_id: str) -> State:
        """Return the observed numbers of one entity; ``KeyError`` for unknown or foreign ids."""
        try:
            adapter, instance, native_id = parse_id(entity_id)
        except ValueError:
            raise KeyError(entity_id) from None
        if adapter != self.adapter_id or instance != self.instance:
            raise KeyError(entity_id)
        _, stats, items = await self._snapshot()
        if native_id not in items:
            raise KeyError(entity_id)
        kind, name, attributes = items[native_id]
        service = _mapping(_mapping(stats).get("service"))
        data: dict[str, Any]
        if kind == "nvr":
            data = {
                "version": attributes["version"],
                "uptime_s": _number(service.get("uptime")),
                "latest_version": _scalar(service.get("latest_version")),
            }
        elif kind == "camera":
            cam = _mapping(_mapping(_mapping(stats).get("cameras")).get(name))
            data = {
                "enabled": attributes["enabled"],
                "camera_fps": _number(cam.get("camera_fps")),
                "process_fps": _number(cam.get("process_fps")),
                "detection_fps": _number(cam.get("detection_fps")),
                "skipped_fps": _number(cam.get("skipped_fps")),
            }
        elif kind == "detector":
            det = _mapping(_mapping(_mapping(stats).get("detectors")).get(name))
            data = {"inference_speed_ms": _number(det.get("inference_speed"))}
        else:
            disk = _mapping(_mapping(service.get("storage")).get(name))
            data = {
                "total_mib": _number(disk.get("total")),
                "used_mib": _number(disk.get("used")),
                "free_mib": _number(disk.get("free")),
            }
        return State(entity_id=entity_id, data=data, observed_at=datetime.now(UTC))

    async def metrics(self) -> list[Metric]:
        """Return fps, detector speed, storage and retained-event numbers (spec section 6)."""
        stats = _mapping(await self._get("/api/stats"))
        summary = await self._get("/api/events/summary")
        out: list[Metric] = []

        def add(name: str, native_id: str, value: Any, unit: str | None) -> None:
            number = _number(value)
            if number is not None:
                entity = format_id(self.adapter_id, self.instance, native_id)
                out.append(Metric(name=name, value=float(number), unit=unit, entity_id=entity))

        for cam, values in _mapping(stats.get("cameras")).items():
            if isinstance(cam, str) and cam and isinstance(values, dict):
                for key in ("camera_fps", "process_fps", "detection_fps"):
                    add(key, f"camera/{cam}", values.get(key), "fps")
        for det, values in _mapping(stats.get("detectors")).items():
            if isinstance(det, str) and det and isinstance(values, dict):
                add("inference_speed", f"detector/{det}", values.get("inference_speed"), "ms")
        storage = _mapping(_mapping(stats.get("service")).get("storage"))
        for mount, values in storage.items():
            native = mount.removeprefix("/") if isinstance(mount, str) else ""
            if native and isinstance(values, dict):
                add("storage_used", f"storage/{native}", values.get("used"), "MiB")
                add("storage_total", f"storage/{native}", values.get("total"), "MiB")
        counts: dict[str, int] = {}
        for row in summary if isinstance(summary, list) else []:
            camera = row.get("camera") if isinstance(row, dict) else None
            count = row.get("count") if isinstance(row, dict) else None
            if isinstance(camera, str) and camera and isinstance(count, int):
                if not isinstance(count, bool):
                    counts[camera] = counts.get(camera, 0) + count
        for camera, total in counts.items():
            add("events_retained", f"camera/{camera}", total, None)
        return sorted(out, key=lambda metric: (metric.entity_id or "", metric.name))


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _scalar(value: Any) -> str | int | float | bool | None:
    """Return a scalar, else ``None``; strings with ``://`` (stream URLs) are never copied."""
    if isinstance(value, str):
        return None if "://" in value else value[:256]
    return value if value is None or isinstance(value, bool | int | float) else None


def _number(value: Any) -> int | float | None:
    return value if isinstance(value, int | float) and not isinstance(value, bool) else None


def _native_items(config: Any, stats: Any) -> dict[str, tuple[str, str, dict[str, Any]]]:
    """Map config and stats to native ids (spec section 4); no stream settings are copied."""
    service = _mapping(_mapping(stats).get("service"))
    version = service.get("version")
    items: dict[str, tuple[str, str, dict[str, Any]]] = {
        "server": (
            "nvr",
            "Frigate",
            {
                "version": version[:40]
                if isinstance(version, str) and "://" not in version
                else None
            },
        )
    }
    for name, cam in _mapping(_mapping(config).get("cameras")).items():
        if isinstance(name, str) and name and isinstance(cam, dict):
            detect = _mapping(cam.get("detect"))
            items[f"camera/{name}"] = (
                "camera",
                name,
                {
                    "enabled": _scalar(cam.get("enabled")),
                    "detect_enabled": _scalar(detect.get("enabled")),
                    "record_enabled": _scalar(_mapping(cam.get("record")).get("enabled")),
                    "width": _scalar(detect.get("width")),
                    "height": _scalar(detect.get("height")),
                    "detect_fps": _scalar(detect.get("fps")),
                },
            )
    for name, det in _mapping(_mapping(config).get("detectors")).items():
        if isinstance(name, str) and name and isinstance(det, dict):
            items[f"detector/{name}"] = ("detector", name, {"type": _scalar(det.get("type"))})
    for mount, disk in _mapping(service.get("storage")).items():
        native = mount.removeprefix("/") if isinstance(mount, str) else ""
        if native and isinstance(disk, dict):
            items[f"storage/{native}"] = (
                "storage",
                mount,
                {"mount_type": _scalar(disk.get("mount_type"))},
            )
    return items


def _health(status: HealthStatus, reason: ErrorCode | None, detail: str) -> Health:
    return Health(status=status, reason=reason, detail=detail, checked_at=datetime.now(UTC))


def _version(stats: Any) -> tuple[int, int] | None:
    """Return ``(major, minor)`` of ``stats["service"]["version"]``, else ``None``."""
    service = stats.get("service") if isinstance(stats, dict) else None
    raw = service.get("version") if isinstance(service, dict) else None
    match = _VERSION_RE.match(raw) if isinstance(raw, str) else None
    return (int(match.group(1)), int(match.group(2))) if match else None


def _disabled(camera: Any) -> bool:
    return isinstance(camera, dict) and camera.get("enabled") is False


def _camera_health(camera: Any, camera_stats: Any) -> Health:
    if _disabled(camera):
        detail = "switched off in Frigate"
        return _health(HealthStatus.DOWN, ErrorCode.SWITCHED_OFF, detail)
    if not _has_frames(camera_stats):
        return _health(HealthStatus.DOWN, ErrorCode.DEGRADED, "Frigate gets no pictures from it")
    return _health(HealthStatus.UP, None, "Frigate gets pictures from it")


def _has_frames(camera_stats: Any) -> bool:
    fps = camera_stats.get("camera_fps") if isinstance(camera_stats, dict) else None
    return isinstance(fps, int | float) and not isinstance(fps, bool) and fps > 0
