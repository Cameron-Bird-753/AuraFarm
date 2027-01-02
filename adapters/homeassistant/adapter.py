"""Home Assistant adapter: read-only, over the REST API, one long-lived token per instance.

Every request is a GET sent through ``_get``, which allows only the paths of
``ALLOWED_PATHS`` and ``/api/states/<entity_id>``. The adapter never calls HA
services, templates or events. The whole adapter lives in this one file
because the hub loads it by file path.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from aurafarm_sdk.fixtures import redact_text
from aurafarm_sdk.http import AdapterHttpError, HttpConfig, get_json, health_from_error, make_client
from aurafarm_sdk.ids import format_id, parse_id
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus, Metric, State
from aurafarm_sdk.secrets import SecretReader
from pydantic import BaseModel, ConfigDict, field_validator

#: Entity domains discovered when ``domains`` is not configured.
DEFAULT_DOMAINS = (
    "binary_sensor",
    "climate",
    "cover",
    "fan",
    "light",
    "lock",
    "sensor",
    "switch",
    "update",
)

#: ``<domain>.<object_id>``, lower case only.
ENTITY_ID_PATTERN = r"^[a-z0-9_]+\.[a-z0-9_]+$"

#: The fixed GET paths; ``/api/states/<entity_id>`` is allowed on top of these.
ALLOWED_PATHS = ("/api/", "/api/config", "/api/states")

_DOMAIN_RE = re.compile(r"^[a-z0-9_]+$")
_ENTITY_RE = re.compile(ENTITY_ID_PATTERN)
_STATE_RE = re.compile(r"^[A-Z_]+$")

#: The only attributes that leave the adapter. Any other may hold a signed URL, a
#: password or a position, under a name that the integration chose.
ALLOWED_ATTRIBUTES = ("friendly_name", "device_class", "unit_of_measurement", "state_class")

#: Access tokens of entities (``secrets.token_hex(32)``) and other long hex values.
_HEX_RE = re.compile(r"[0-9a-f]{32,}", re.IGNORECASE)

_SECRET_UNAVAILABLE = "secret 'token' not available"
_SECRET_MALFORMED = "secret 'token' is not one line of plain ASCII without spaces"


class HaConfig(BaseModel):
    """Per-instance config: the ``http`` block and the entity domains to discover."""

    model_config = ConfigDict(extra="forbid")

    http: HttpConfig
    domains: list[str] = list(DEFAULT_DOMAINS)

    @field_validator("domains")
    @classmethod
    def _valid_domains(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("domains must not be empty")
        for domain in value:
            if not isinstance(domain, str) or not _DOMAIN_RE.fullmatch(domain):
                raise ValueError(f"domain {domain!r} must match ^[a-z0-9_]+$")
        return value

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> HaConfig:
        """Build the config from an instance's ``config`` mapping (``ValueError`` on error)."""
        for key in config:
            if key not in ("http", "domains"):
                raise ValueError(f"unknown config key {key!r}: allowed keys are 'http', 'domains'")
        values: dict[str, Any] = {"http": HttpConfig.from_config(config)}
        if "domains" in config:
            values["domains"] = config["domains"]
        return cls.model_validate(values)


def safe_attributes(attrs: Any) -> dict[str, str | int | float | bool | None]:
    """Keep the allowed attributes that are scalars and hold no URL or token."""
    if not isinstance(attrs, Mapping):
        return {}
    kept: dict[str, str | int | float | bool | None] = {}
    for key in ALLOWED_ATTRIBUTES:
        if key in attrs:
            value = _scalar(attrs[key])
            if value is not None or attrs[key] is None:
                kept[key] = value
    return kept


async def _get(client: httpx.AsyncClient, path: str) -> Any:
    """GET ``path`` if it is allowed, else raise ``ValueError`` before any request."""
    if path not in ALLOWED_PATHS:
        prefix = "/api/states/"
        if not (path.startswith(prefix) and _ENTITY_RE.fullmatch(path[len(prefix) :])):
            raise ValueError(f"path not allowed: {path!r}")
    return await get_json(client, path)


class HomeAssistantAdapter:
    """Contract v1 adapter for one Home Assistant instance."""

    adapter_id = "homeassistant"
    instance_entity = "core"

    def __init__(
        self,
        instance: str,
        config: Mapping[str, Any],
        secrets: SecretReader,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.instance = instance
        self._config = HaConfig.from_config(config)
        self._secrets = secrets
        self._transport = transport
        self._seen: dict[str, Health] = {}

    def entity_health(self, entity_id: str) -> Health | None:
        """Whether Home Assistant could reach the device at the last answer; asks nothing."""
        return self._seen.get(parse_id(entity_id)[2])

    def _headers(self) -> dict[str, str]:
        """Read the token now (never stored) and return the Authorization header."""
        try:
            token = self._secrets.get("token")
        except (LookupError, PermissionError):
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _SECRET_UNAVAILABLE) from None
        token = token.strip() if isinstance(token, str) else ""
        if not token:
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _SECRET_UNAVAILABLE)
        # Anything else cannot be sent as a header and would look like a dead server.
        if not token.isascii() or not token.isprintable() or " " in token:
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _SECRET_MALFORMED)
        return {"Authorization": f"Bearer {token}"}

    def _client(self) -> httpx.AsyncClient:
        return make_client(self._config.http, headers=self._headers(), transport=self._transport)

    async def health(self) -> Health:
        """Check the API, then the core config (spec section 3); never raises for these cases."""
        try:
            async with self._client() as client:
                root = await _get(client, "/api/")
                if not isinstance(root, dict) or "message" not in root:
                    return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, "unexpected response")
                core = await _get(client, "/api/config")
        except AdapterHttpError as err:
            self._seen = {}
            return health_from_error(err)
        if not isinstance(core, dict):
            return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, "unexpected response")
        if core.get("recovery_mode") is True:
            return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, "recovery mode")
        if core.get("safe_mode") is True:
            return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, "safe mode")
        if "state" in core and core["state"] != "RUNNING":
            raw = core["state"]
            cut = raw[:32] if isinstance(raw, str) else ""
            detail = f"core state {cut}" if _STATE_RE.fullmatch(cut) else "core state unknown"
            return _health(HealthStatus.DEGRADED, ErrorCode.DEGRADED, detail)
        version = core.get("version")
        year = _year(version)
        if year is None:
            return _health(HealthStatus.DEGRADED, ErrorCode.UNSUPPORTED_VERSION, "version unknown")
        if year < 2024:
            return _health(
                HealthStatus.DEGRADED, ErrorCode.UNSUPPORTED_VERSION, f"version {version[:32]}"
            )
        return _health(HealthStatus.UP, None, f"Home Assistant {version[:32]}")

    async def _states(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Return the ``/api/states`` objects whose id is valid and domain is configured."""
        body = await _get(client, "/api/states")
        if not isinstance(body, list):
            raise AdapterHttpError(ErrorCode.DEGRADED, "unexpected response")
        self._seen = _entity_healths(body)
        domains = set(self._config.domains)
        matching: list[dict[str, Any]] = []
        for item in body:
            if not isinstance(item, dict):
                continue
            entity_id = item.get("entity_id")
            if not isinstance(entity_id, str) or not _ENTITY_RE.fullmatch(entity_id):
                continue
            if entity_id.split(".", 1)[0] in domains:
                matching.append(item)
        return matching

    async def discover(self) -> list[Entity]:
        """Return the core entity and one entity per configured-domain state, sorted by id."""
        async with self._client() as client:
            core = await _get(client, "/api/config")
            states = await self._states(client)
        version = core.get("version") if isinstance(core, dict) else None
        entities: dict[str, Entity] = {}
        core_id = format_id(self.adapter_id, self.instance, "core")
        entities[core_id] = Entity(
            id=core_id,
            kind="homeassistant",
            name="Home Assistant",
            attributes={"version": version if isinstance(version, str) else None},
        )
        for item in states:
            entity_id = item["entity_id"]
            global_id = format_id(self.adapter_id, self.instance, entity_id)
            if global_id in entities:
                continue
            domain = entity_id.split(".", 1)[0]
            raw = item.get("attributes")
            attrs = raw if isinstance(raw, dict) else {}
            safe = safe_attributes(attrs)
            friendly = safe.get("friendly_name")
            attributes: dict[str, str | int | float | bool | None] = {"domain": domain}
            if isinstance(safe.get("device_class"), str):
                attributes["device_class"] = safe["device_class"]
            if isinstance(safe.get("unit_of_measurement"), str):
                attributes["unit"] = safe["unit_of_measurement"]
            entities[global_id] = Entity(
                id=global_id,
                kind=domain,
                name=friendly[:128] if isinstance(friendly, str) and friendly else entity_id,
                attributes=attributes,
            )
        return sorted(entities.values(), key=lambda entity: entity.id)

    async def state(self, entity_id: str) -> State:
        """Return the state of ``core`` or one entity; ``KeyError`` for unknown or foreign ids."""
        try:
            adapter, instance, native_id = parse_id(entity_id)
        except ValueError:
            raise KeyError(entity_id) from None
        if adapter != self.adapter_id or instance != self.instance:
            raise KeyError(entity_id)
        if native_id != "core" and not _ENTITY_RE.fullmatch(native_id):
            raise KeyError(entity_id)
        async with self._client() as client:
            if native_id == "core":
                core = await _get(client, "/api/config")
                if not isinstance(core, dict):
                    raise AdapterHttpError(ErrorCode.DEGRADED, "unexpected response")
                components = core.get("components")
                data: dict[str, Any] = {
                    "version": _scalar(core.get("version")),
                    "state": _scalar(core.get("state")),
                    "recovery_mode": _scalar(core.get("recovery_mode")),
                    "safe_mode": _scalar(core.get("safe_mode")),
                    "time_zone": _scalar(core.get("time_zone")),
                    "components": len(components) if isinstance(components, list) else None,
                }
            else:
                try:
                    item = await _get(client, f"/api/states/{native_id}")
                except AdapterHttpError as err:
                    if err.detail == "HTTP 404":
                        raise KeyError(entity_id) from None
                    raise
                if not isinstance(item, dict):
                    raise AdapterHttpError(ErrorCode.DEGRADED, "unexpected response")
                data = {
                    "state": _scalar(item.get("state")),
                    "last_changed": _scalar(item.get("last_changed")),
                    "last_updated": _scalar(item.get("last_updated")),
                    "attributes": safe_attributes(item.get("attributes")),
                }
        return State(entity_id=entity_id, data=data, observed_at=datetime.now(UTC))

    async def metrics(self) -> list[Metric]:
        """Return entity counts and one metric per numeric sensor that has a unit."""
        async with self._client() as client:
            states = await self._states(client)
        unavailable = sum(1 for item in states if item.get("state") in ("unavailable", "unknown"))
        metrics = [
            Metric(name="entities_total", value=float(len(states)), unit="count"),
            Metric(name="entities_unavailable", value=float(unavailable), unit="count"),
        ]
        sensors: list[Metric] = []
        for item in states:
            entity_id = item["entity_id"]
            unit = safe_attributes(item.get("attributes")).get("unit_of_measurement")
            if not entity_id.startswith("sensor.") or not isinstance(unit, str):
                continue
            value = _number(item.get("state"))
            if value is not None:
                global_id = format_id(self.adapter_id, self.instance, entity_id)
                sensors.append(Metric(name=entity_id, value=value, unit=unit, entity_id=global_id))
        return metrics + sorted(sensors, key=lambda m: m.name)


def _scalar(value: Any) -> str | int | float | bool | None:
    """Return a scalar (strings cut to 256), else ``None``; also for a URL or a token."""
    if isinstance(value, str):
        if "://" in value or redact_text(value) != value or _HEX_RE.search(value):
            return None
        return value[:256]
    return value if value is None or isinstance(value, bool | int | float) else None


def _number(value: Any) -> float | None:
    """Parse a state string as a finite float, else ``None``."""
    if not isinstance(value, str):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _health(status: HealthStatus, reason: ErrorCode | None, detail: str) -> Health:
    return Health(status=status, reason=reason, detail=detail, checked_at=datetime.now(UTC))


def _entity_healths(states: list[Any]) -> dict[str, Health]:
    """Reachable or not, never the value itself; ``unknown`` and no state are left out."""
    seen: dict[str, Health] = {}
    for item in states:
        if not isinstance(item, dict) or not isinstance(item.get("entity_id"), str):
            continue
        state = item.get("state")
        if state == "unavailable":
            detail = "unavailable in Home Assistant"
            health = _health(HealthStatus.DOWN, ErrorCode.DEGRADED, detail)
        elif isinstance(state, str) and state not in ("", "unknown"):
            health = _health(HealthStatus.UP, None, "available in Home Assistant")
        else:
            continue
        seen.setdefault(item["entity_id"], health)
    return seen


def _year(version: Any) -> int | None:
    """Return the integer before the first ``.`` of a version string, else ``None``."""
    if not isinstance(version, str):
        return None
    head = version.split(".", 1)[0]
    return int(head) if head.isascii() and head.isdigit() else None
