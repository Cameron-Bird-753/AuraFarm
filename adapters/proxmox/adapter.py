"""Proxmox VE adapter: read-only, over the REST API, one API token per instance.

Every request is a GET sent through ``aurafarm_sdk.http.get_json``. The whole
adapter lives in this one file because the hub loads it by file path.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from aurafarm_sdk.activity import (
    Activity,
    BackupJob,
    BackupRun,
    BackupStorage,
    Change,
    Gap,
    GuestBackups,
    GuestRun,
)
from aurafarm_sdk.http import AdapterHttpError, HttpConfig, get_json, health_from_error, make_client
from aurafarm_sdk.ids import format_id, parse_id
from aurafarm_sdk.models import Entity, ErrorCode, Health, HealthStatus, Metric, State
from aurafarm_sdk.secrets import SecretReader

#: The whole Proxmox token: ``USER@REALM!TOKENID=SECRET``.
_TOKEN_RE = re.compile(r"^[^@\s]+@[^!\s]+![^=\s]+=\S+$")

_TOKEN_FORM = "api_token must have the form USER@REALM!TOKENID=SECRET"


_NODE = r"[A-Za-z0-9][A-Za-z0-9.-]*"
_STORAGE = r"[A-Za-z][A-Za-z0-9._-]*"
_UPID = r"UPID:[A-Za-z0-9.@!:_-]+"

#: Every path this adapter may read. Names in a path come from Proxmox, so they are
#: matched too: none can lead to another path.
_PATHS = re.compile(
    r"/api2/json/(?:version|nodes|access/permissions"
    r"|cluster/(?:resources|backup|backup-info/not-backed-up)"
    rf"|nodes/{_NODE}/tasks(?:/{_UPID}/log)?"
    rf"|nodes/{_NODE}/storage/{_STORAGE}/content)"
)


async def _get(
    client: httpx.AsyncClient, path: str, params: Mapping[str, str] | None = None
) -> Any:
    """GET one of :data:`_PATHS`; anything else is refused before it is sent."""
    if not _PATHS.fullmatch(path):
        raise AdapterHttpError(ErrorCode.DEGRADED, "path not allowed")
    return await get_json(client, path, params=params)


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
        self._logs: dict[str, _Log] = {}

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
                version_data = _data(await _get(client, "/api2/json/version"), dict)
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
                nodes = _data(await _get(client, "/api2/json/nodes"), list)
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
                found = _data(await _get(client, "/api2/json/cluster/resources"), list)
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

    async def activity(self) -> Activity:
        """Return backups and recent tasks (``docs/architecture/backups-spec.md``).

        Only a failing ``cluster/resources`` raises. Any other part that cannot be read
        becomes a gap, and what depends on it is "not known".
        """
        try:
            headers = self.auth_headers()
        except ValueError:
            raise AdapterHttpError(ErrorCode.AUTH_FAILED, _TOKEN_FORM) from None
        async with make_client(self._http, headers=headers, transport=self._transport) as client:
            resources = _data(await _get(client, "/api2/json/cluster/resources"), list)
            reader = _ActivityReader(client, self._logs, self.instance, resources)
            return await reader.read()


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
    """The state Proxmox reports; ``None`` for a template, ``unknown`` or nothing."""
    status = item.raw.get("status")
    if item.attributes.get("template"):
        return None  # it never runs, so "stopped" says nothing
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


# --- activity(): backups and recent tasks, see docs/architecture/backups-spec.md ---

#: Newest tasks read per node, of any type and of type ``vzdump``. The queries are fixed
#: (no ``since``), so they can be recorded as fixtures.
_TASKS = 300
_VZDUMPS = 200
#: Backup logs read in one call, newest first; the next call goes on with the rest.
_LOGS_PER_CALL = 40
#: Parsed logs kept. A finished log never changes, so it is read once.
_LOGS_KEPT = 2000
_LOG_LINES = 10000
#: Requests sent at the same time.
_AT_ONCE = 4
_TEXT_MAX = 200

#: Tasks that only open a screen: they change nothing and would fill the list.
_CONSOLES = frozenset({"vncproxy", "vncshell", "spiceproxy", "spiceshell", "termproxy"})

_KINDS: dict[str, str] = {
    "qmstart": "start",
    "vzstart": "start",
    "hastart": "start",
    "startall": "start",
    "qmresume": "start",
    "vzresume": "start",
    "qmstop": "stop",
    "vzstop": "stop",
    "hastop": "stop",
    "stopall": "stop",
    "qmshutdown": "stop",
    "vzshutdown": "stop",
    "qmsuspend": "stop",
    "vzsuspend": "stop",
    "suspendall": "stop",
    "qmreboot": "restart",
    "vzreboot": "restart",
    "qmreset": "restart",
    "qmigrate": "migrate",
    "vzmigrate": "migrate",
    "hamigrate": "migrate",
    "migrateall": "migrate",
    "qmsnapshot": "snapshot",
    "vzsnapshot": "snapshot",
    "qmdelsnapshot": "snapshot",
    "vzdelsnapshot": "snapshot",
    "qmrollback": "snapshot",
    "vzrollback": "snapshot",
    "vzdump": "backup",
    "qmrestore": "restore",
    "vzrestore": "restore",
    "qmcreate": "create",
    "vzcreate": "create",
    "qmclone": "create",
    "vzclone": "create",
    "qmdestroy": "delete",
    "vzdestroy": "delete",
    "qmconfig": "change",
    "qmmove": "change",
    "qmtemplate": "change",
    "vztemplate": "change",
    "resize": "change",
}

_LOG_START = re.compile(r"INFO: Starting Backup of VM (\d+) \(\w+\)")
_LOG_TIME = re.compile(r"INFO: Backup started at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)")
_LOG_SIZE = re.compile(r"INFO: archive file size: (\d+(?:\.\d+)?)([KMGT]B)")
_LOG_DONE = re.compile(r"INFO: Finished Backup of VM (\d+) \((\d+):(\d\d):(\d\d)\)")
_LOG_FAILED = re.compile(r"ERROR: Backup of VM (\d+) failed - (.*)", re.DOTALL)
_LOG_HEAD = re.compile(
    r"INFO: starting new backup job: vzdump((?: \d+)+(?= |$)|(?= .*--(?:all|pool) )).*"
)
_LOG_STORAGE = re.compile(r" --storage (\S+)")
_LOG_END = re.compile(r"TASK (?:OK|ERROR|WARNINGS).*|INFO: Backup job finished .*")
#: Any mention of a guest, also in a line that is not understood.
_LOG_GUEST = re.compile(r"\b(?:VM|CT|guest|container)\s+(\d+)\b", re.IGNORECASE)
_SIZES = {"KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}


@dataclass
class _Part:
    """One guest's share of a backup log. ``local`` is the node's clock, without a zone."""

    vmid: int
    local: datetime | None = None
    seconds: int | None = None
    ok: bool | None = None
    reason: str | None = None
    size: int | None = None


@dataclass
class _Log:
    parts: list[_Part]
    #: Guests the log should tell about but does not; ``None``: it could be any guest.
    unclear: set[int] | None
    #: The storage its first line names.
    storage: str | None = None


@dataclass
class _Task:
    upid: str
    node: str
    type: str
    #: The guest of the task, when it is about one.
    vmid: int | None
    start: datetime
    end: datetime | None
    result: str
    detail: str | None
    log: _Log | None = None
    #: ``(vmid, run)`` of every guest a finished backup task dealt with.
    runs: list[tuple[int, BackupRun]] = field(default_factory=list)


def _time(value: Any) -> datetime | None:
    if not _is_number(value) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _short(value: str) -> str | None:
    """One line of printable text, cut to a length that fits a table."""
    text = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    return f"{text[: _TEXT_MAX - 1]}…" if len(text) > _TEXT_MAX else text or None


def _result(status: Any, ended: bool) -> tuple[str, str | None]:
    """Map the ``status`` of a task: ``OK``, ``WARNINGS: 2`` or the error itself."""
    if not ended:
        return "running", None
    if not isinstance(status, str) or not status or status == "unexpected status":
        return "unknown", None
    if status == "OK":
        return "ok", None
    return "warning" if status.startswith("WARNINGS") else "failed", _short(status)


def _task(raw: Any, node: str) -> _Task | None:
    if not isinstance(raw, dict):
        return None
    upid, kind, start = _text(raw.get("upid")), _text(raw.get("type")), _time(raw.get("starttime"))
    if upid is None or kind is None or start is None:
        return None
    end = _time(raw.get("endtime"))
    result, detail = _result(raw.get("status"), end is not None)
    return _Task(upid, node, kind, _vmid(raw.get("id")), start, end, result, detail)


def _parse_log(lines: list[Any]) -> _Log:
    """Read what happened to each guest from the lines vzdump itself writes.

    A log that is empty, cut off or worded differently must not look like "no backup":
    ``unclear`` holds the guests it leaves open.
    """
    parts: list[_Part] = []
    named: set[int] | None = None
    mentioned: set[int] = set()
    last = ""
    storage: str | None = None
    for line in lines:
        text = line.get("t") if isinstance(line, dict) else None
        if not isinstance(text, str):
            continue
        text = text.rstrip()
        last = text or last
        mentioned.update(int(vmid) for vmid in _LOG_GUEST.findall(text))
        if named is None and (match := _LOG_HEAD.fullmatch(text)):
            named = {int(vmid) for vmid in match[1].split()}
            if target := _LOG_STORAGE.search(text):
                storage = target[1]
            continue
        if match := _LOG_START.fullmatch(text):
            parts.append(_Part(int(match[1])))
            continue
        if match := _LOG_FAILED.fullmatch(text):
            vmid = int(match[1])
            if not parts or parts[-1].vmid != vmid or parts[-1].ok is not None:
                parts.append(_Part(vmid))
            parts[-1].ok = False
            parts[-1].reason = _short(match[2])
            continue
        if not parts or parts[-1].ok is not None:
            continue
        part = parts[-1]
        if match := _LOG_TIME.fullmatch(text):
            try:
                part.local = datetime.strptime(match[1], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                part.local = None
        elif match := _LOG_SIZE.fullmatch(text):
            part.size = int(float(match[1]) * _SIZES[match[2]])
        elif (match := _LOG_DONE.fullmatch(text)) and int(match[1]) == part.vmid:
            part.ok = True
            part.seconds = int(match[2]) * 3600 + int(match[3]) * 60 + int(match[4])
    unclear: set[int] | None = ((named or set()) | mentioned) - {part.vmid for part in parts}
    # A job for all guests or a pool does not name them, so only a whole log is clear.
    if not named and (named is None or unclear or not parts or not _LOG_END.fullmatch(last)):
        unclear = None
    return _Log(parts, unclear, storage)


def _leaves_open(task: _Task, vmid: int) -> bool:
    """Whether a finished backup task may have dealt with a guest without this being known."""
    if any(of == vmid for of, _ in task.runs):
        return False
    if task.vmid is not None:
        return task.vmid == vmid
    if task.log is None or task.log.unclear is None:
        return True
    return vmid in task.log.unclear or any(part.vmid == vmid for part in task.log.parts)


def _runs(task: _Task) -> list[tuple[int, BackupRun]]:
    """Turn a finished backup task and its log into one run per guest.

    The log has the node's local time without a zone. The differences between its times
    are added to the start of the task, which is a real point in time.
    """
    if task.end is None:
        return []
    runs: list[tuple[int, BackupRun]] = []
    parts = task.log.parts if task.log is not None else []
    first = next((part.local for part in parts if part.local is not None), None)
    start = task.start
    for part in parts:
        if part.local is not None and first is not None:
            start = min(max(task.start + (part.local - first), task.start), task.end)
        if part.ok is None and task.detail == "job errors":
            continue  # some guest failed, and the log does not say whether it was this one
        end = task.end
        if part.seconds is not None:
            end = min(start + timedelta(seconds=part.seconds), task.end)
        # No last line: go by the task, which also says when it was interrupted.
        ok = task.result in ("ok", "warning") if part.ok is None else part.ok
        reason = None if ok else part.reason or task.detail or "the backup did not finish"
        size = part.size if ok else None
        run = BackupRun(started_at=start, ended_at=end, ok=ok, reason=reason, size_bytes=size)
        runs.append((part.vmid, run))
    if task.vmid is not None and all(vmid != task.vmid for vmid, _ in runs):
        if task.result in ("ok", "warning", "failed"):
            ok = task.result != "failed"
            reason = None if ok else task.detail
            run = BackupRun(started_at=task.start, ended_at=task.end, ok=ok, reason=reason)
            runs.append((task.vmid, run))
    return runs


#: Paths Proxmox lists whenever the token has any right on them.
_ALWAYS_LISTED = frozenset({"/nodes", "/storage", "/vms"})


class _Rights:
    """What the token may do, from ``access/permissions`` (``None``: could not be read)."""

    def __init__(self, tree: dict[str, Any] | None) -> None:
        self.known = tree is not None
        self._tree = {k: v for k, v in (tree or {}).items() if isinstance(v, dict)}

    def has(self, privilege: str, path: str) -> bool:
        """Proxmox lists the paths with an own entry; the others inherit what propagates."""
        own = self._tree.get(path)
        if own is not None:
            return privilege in own
        while path != "/" and path not in _ALWAYS_LISTED:
            path = path.rsplit("/", 1)[0] or "/"
            above = self._tree.get(path)
            if above is not None:
                return bool(above.get(privilege))
        return False


def _number(value: Any) -> int | None:
    return int(value) if _is_number(value) else None


def _ids(value: Any) -> set[int]:
    """Read a guest list such as ``100,101``."""
    if _vmid(value) is not None:
        return {int(value)}
    if not isinstance(value, str):
        return set()
    return {int(part) for part in re.split(r"[,;\s]+", value) if part.isascii() and part.isdigit()}


class _ActivityReader:
    """One reading of ``activity()``."""

    def __init__(
        self, client: httpx.AsyncClient, logs: dict[str, _Log], instance: str, resources: list[Any]
    ) -> None:
        self._client = client
        self._logs = logs
        self._instance = instance
        self._items = _native_items(resources)
        self._guests = {
            item.attributes["vmid"]: (native, item)
            for native, item in self._items.items()
            if item.kind in ("vm", "lxc")
        }
        self._slots = asyncio.Semaphore(_AT_ONCE)
        self._gaps: list[Gap] = []
        #: The guests whose files were visible, by storage and node (``None``: shared).
        self._seen: dict[tuple[str, str | None], set[int]] = {}

    async def _list(self, path: str, params: Mapping[str, str] | None = None) -> list[Any]:
        async with self._slots:
            return _data(await _get(self._client, path, params), list)

    def _gap(self, area: str, where: str | None, error: AdapterHttpError | str) -> None:
        """Note what is missing. The token itself works, so a 401 or 403 is a missing right."""
        if isinstance(error, AdapterHttpError):
            refused = error.code is ErrorCode.AUTH_FAILED
            error = "not_allowed" if refused else error.code.value
        self._gaps.append(Gap(area=area, where=where, reason=error))

    async def _read(
        self, area: str, where: str | None, path: str, params: Mapping[str, str] | None = None
    ) -> list[Any] | None:
        try:
            return await self._list(path, params)
        except AdapterHttpError as error:
            self._gap(area, where, error)
            return None

    async def _rights(self) -> _Rights:
        try:
            async with self._slots:
                body = await _get(self._client, "/api2/json/access/permissions")
            return _Rights(_data(body, dict))
        except AdapterHttpError as error:
            self._gap("rights", None, error)
            return _Rights(None)

    async def read(self) -> Activity:
        rights, jobs, uncovered = await asyncio.gather(
            self._rights(),
            self._read("jobs", None, "/api2/json/cluster/backup"),
            self._read("jobs", None, "/api2/json/cluster/backup-info/not-backed-up"),
        )
        if rights.known and not rights.has("VM.Audit", "/vms"):
            self._gap("guests", None, "not_allowed")
        nodes = sorted(item.name for item in self._items.values() if item.kind == "node")
        per_node = await asyncio.gather(*(self._tasks(node, rights) for node in nodes))
        tasks = {task.upid: task for found, _, _ in per_node for task in found}
        newest = sorted(tasks.values(), key=lambda task: task.start, reverse=True)
        await self._read_logs(newest)
        for task in newest:
            if task.type == "vzdump":
                task.runs = _runs(task)
                if task.log is not None and (
                    task.log.unclear != set()
                    or any(_leaves_open(task, part.vmid) for part in task.log.parts)
                ):
                    self._gap("logs", task.node, "unexpected_format")
        files = await self._files(rights)

        reaches = [reach for _, reach, _ in per_node]
        known = bool(reaches) and all(reach is not None for reach in reaches)
        history_from = max(reaches) if known else None
        froms = [since for _, _, since in per_node]
        return Activity(
            guests=[
                self._guest(vmid, newest, known, history_from, files, jobs, uncovered)
                for vmid in sorted(self._guests)
            ],
            jobs=[_job(raw) for raw in jobs or [] if isinstance(raw, dict)],
            storages=self._storages(),
            changes=[self._change(task) for task in newest if task.type not in _CONSOLES],
            changes_from=max(froms) if froms and all(f is not None for f in froms) else None,
            gaps=list({gap.model_dump_json(): gap for gap in self._gaps}.values()),
        )

    async def _tasks(
        self, node: str, rights: _Rights
    ) -> tuple[list[_Task], datetime | None, datetime | None]:
        """Return the tasks of ``node``, how far back its backup tasks and all tasks go.

        Without ``Sys.Audit`` Proxmox answers with the token's own tasks only, so the list
        says nothing about what did not happen.
        """
        path = f"/api2/json/nodes/{node}/tasks"
        recent, dumps = await asyncio.gather(
            self._read("tasks", node, path, {"source": "all", "limit": str(_TASKS)}),
            self._read(
                "tasks",
                node,
                path,
                {"source": "all", "typefilter": "vzdump", "limit": str(_VZDUMPS)},
            ),
        )
        found = [task for raw in recent or [] if (task := _task(raw, node)) is not None]
        backups = [task for raw in dumps or [] if (task := _task(raw, node)) is not None]
        both = found + backups
        # A node without its numbers is the other sign: Proxmox leaves them out without Sys.Audit.
        raw_node = self._items[f"node/{node}"].raw
        blind = raw_node.get("status") == "online" and not _is_number(raw_node.get("maxcpu"))
        if blind or (rights.known and not rights.has("Sys.Audit", f"/nodes/{node}")):
            self._gap("tasks", node, "not_allowed")
            return both, None, None
        if not rights.known:
            return both, None, None
        since = min((task.start for task in found), default=None)
        reach = None
        if dumps is not None:
            # A full answer stops at the limit; else it goes back as far as the node's history.
            counted = backups if len(dumps) >= _VZDUMPS else both
            reach = min((task.start for task in counted), default=None)
        return both, reach, since

    async def _read_logs(self, newest: list[_Task]) -> None:
        """Attach the log of every finished backup task, reading the ones not seen before."""
        finished = [task for task in newest if task.type == "vzdump" and task.end is not None]
        missing = [task for task in finished if task.upid not in self._logs]
        if len(missing) > _LOGS_PER_CALL:
            self._gap("logs", None, "too_many")
        await asyncio.gather(*(self._read_log(task) for task in missing[:_LOGS_PER_CALL]))
        for task in finished:
            task.log = self._logs.get(task.upid)
        while len(self._logs) > _LOGS_KEPT:
            del self._logs[next(iter(self._logs))]

    async def _read_log(self, task: _Task) -> None:
        path = f"/api2/json/nodes/{task.node}/tasks/{task.upid}/log"
        lines = await self._read("logs", task.node, path, {"limit": str(_LOG_LINES)})
        if lines is None:
            return
        if len(lines) >= _LOG_LINES:
            self._gap("logs", task.node, "too_many")
            return
        self._logs[task.upid] = _parse_log(lines)

    def _backup_storages(self) -> dict[str, _Item]:
        """Storages that take backups; a shared one counts once."""
        found: dict[str, _Item] = {}
        for native, item in sorted(self._items.items()):
            content = item.attributes.get("content")
            if item.kind != "storage" or not isinstance(content, str):
                continue
            if "backup" in content.split(","):
                found.setdefault(item.name if item.attributes["shared"] else native, item)
        return found

    def _storages(self) -> list[BackupStorage]:
        return [
            BackupStorage(
                name=item.name,
                node=item.attributes["node"],
                used_bytes=_number(item.raw.get("disk")),
                total_bytes=_number(item.raw.get("maxdisk")),
            )
            for item in self._backup_storages().values()
        ]

    async def _files(self, rights: _Rights) -> dict[int, list[_File]]:
        """List backup files where the token may see them, per VMID.

        Proxmox drops what the token may not see without saying so, so the rights decide
        whether an empty answer means anything; where they are missing it is not even asked.
        ``self._seen`` keeps the storages that were really listed.
        """
        storages = list(self._backup_storages().values())
        may = [
            item
            for item in storages
            if rights.has("Datastore.Allocate", f"/storage/{item.name}")
            or rights.has("Datastore.AllocateSpace", f"/storage/{item.name}")
        ]
        if rights.known and not storages and not rights.has("Datastore.Audit", "/storage"):
            self._gap("files", None, "not_allowed")
        for item in storages:
            if rights.known and item not in may:
                self._gap("files", item.name, "not_allowed")
        answers = await asyncio.gather(
            *(
                self._read(
                    "files",
                    item.name,
                    f"/api2/json/nodes/{item.attributes['node']}/storage/{item.name}/content",
                    {"content": "backup"},
                )
                for item in may
            )
        )
        files: dict[int, list[_File]] = {}
        for item, answer in zip(may, answers, strict=True):
            if answer is None:
                continue
            owner = rights.has("Datastore.Allocate", f"/storage/{item.name}")
            node = None if item.attributes["shared"] else item.attributes["node"]
            self._seen[item.name, node] = {
                vmid for vmid in self._guests if owner or rights.has("VM.Backup", f"/vms/{vmid}")
            }
            for raw in answer:
                vmid = _vmid(raw.get("vmid")) if isinstance(raw, dict) else None
                if vmid is not None and (file := _file(raw, item.name)) is not None:
                    files.setdefault(vmid, []).append(file)
        if any(len(vmids) < len(self._guests) for vmids in self._seen.values()):
            self._gap("files", None, "not_allowed")
        return files

    def _sees(self, vmid: int, storage: str, node: str) -> bool:
        """Whether the files of a guest on ``storage``, as ``node`` has it, were listed."""
        return any(vmid in self._seen.get((storage, of), ()) for of in (node, None))

    def _proven(
        self, vmid: int, runs: list[tuple[_Task, BackupRun]], files: list[_File]
    ) -> tuple[BackupRun | None, BackupRun | None]:
        """Return the newest good run, and the newest failed one, given the files."""
        good: BackupRun | None = None
        bad = [run for _, run in runs if not run.ok]
        names = {item.name for item in self._backup_storages().values()}
        for task, run in runs:
            if not run.ok:
                continue
            storage = task.log.storage if task.log is not None else None
            made = [file for file in files if _made_by(run, file)]
            if made and all(file.broken for file in made):
                bad.append(run.model_copy(update={"ok": False, "reason": _UNVERIFIED}))
                continue
            if made:
                size = next((f.size for f in made if f.size and not f.broken), run.size_bytes)
                good = run.model_copy(update={"size_bytes": size})
            elif storage is not None and self._sees(vmid, storage, task.node):
                continue  # the task went well, but its file is gone
            else:
                good = run
                if self._seen and storage not in names:
                    self._gap("files", storage, "not_listed")
            break
        return good, max(bad, key=lambda run: run.started_at, default=None)

    def _guest(
        self,
        vmid: int,
        newest: list[_Task],
        known: bool,
        history_from: datetime | None,
        files: dict[int, list[_File]],
        jobs: list[Any] | None,
        uncovered: list[Any] | None,
    ) -> GuestBackups:
        native, item = self._guests[vmid]
        since = _new_since(vmid, newest) or datetime.min.replace(tzinfo=UTC)
        runs = [
            (task, run)
            for task in newest
            for of, run in task.runs
            if of == vmid and run.started_at >= since
        ]
        runs.sort(key=lambda pair: pair[1].started_at, reverse=True)
        own = [
            file
            for file in files.get(vmid, [])
            if file.made >= since and file.kind in (None, item.kind)
        ]
        good, failed = self._proven(vmid, runs, own)
        # Two Proxmox hosts can share a storage, and both can have a guest with this number.
        foreign = {
            file.storage
            for file in own
            if not any(_made_by(run, file) for _, run in runs)
            and (good is None or file.made > good.started_at)
        }
        for storage in sorted(foreign):
            self._gap("files", storage, "no_task")
        unread = any(
            task.type == "vzdump"
            and (task.end is None and good is None or task.end is not None and task.end >= since)
            and _leaves_open(task, vmid)
            and (good is None or task.start > good.started_at)
            for task in newest
        )
        storages = self._backup_storages().values()
        return GuestBackups(
            entity_id=format_id("proxmox", self._instance, native),
            name=item.name,
            kind=item.kind,
            node=item.attributes["node"],
            template=item.attributes["template"] is True,
            job=self._cover(vmid, item, jobs, uncovered),
            last_good=good,
            last_failed=failed,
            complete=known and not unread and not foreign,
            history_from=history_from,
            files_listed=bool(storages)
            and all(self._sees(vmid, s.name, s.attributes["node"]) for s in storages),
        )

    def _cover(
        self, vmid: int, item: _Item, jobs: list[Any] | None, uncovered: list[Any] | None
    ) -> str:
        """Whether a job covers the guest. Proxmox's own list also counts disabled jobs."""
        if jobs is None:
            return "unknown"
        vzdumps = [job for job in jobs if isinstance(job, dict)]
        matching = [job for job in vzdumps if _covers(job, vmid, item)]
        if any(_enabled(job) for job in matching):
            return "yes"
        if matching:
            return "disabled"
        if uncovered is None:
            return "unknown" if any(job.get("pool") for job in vzdumps) else "none"
        if any(isinstance(raw, dict) and _vmid(raw.get("vmid")) == vmid for raw in uncovered):
            return "none"
        # Covered by a pool whose members are not all visible here.
        pools = [job for job in vzdumps if job.get("pool")]
        if not pools:
            return "unknown"
        states = {_enabled(job) for job in pools}
        return "unknown" if len(states) > 1 else "yes" if True in states else "disabled"

    def _name(self, vmid: int, task: str = "") -> tuple[str | None, str]:
        """GlobalId and name of a guest; a deleted one has no id to link to."""
        known = self._guests.get(vmid)
        if known is not None:
            return format_id("proxmox", self._instance, known[0]), known[1].name
        kind = "vm" if task.startswith("qm") else "lxc" if task.startswith("vz") else "guest"
        return None, f"{'guest' if task == 'vzdump' else kind} {vmid}"

    def _change(self, task: _Task) -> Change:
        entity_id, guest = (None, None) if task.vmid is None else self._name(task.vmid, task.type)
        runs = []
        for vmid, run in task.runs:
            run_id, name = self._name(vmid)
            runs.append(
                GuestRun(
                    entity_id=run_id,
                    name=name,
                    started_at=run.started_at,
                    ended_at=run.ended_at,
                    result="ok" if run.ok else "failed",
                    detail=run.reason,
                )
            )
        detail = task.detail
        if task.vmid is not None and task.result == "failed":
            detail = next((run.reason for _, run in task.runs if run.reason), detail)
        return Change(
            id=task.upid,
            kind=_KINDS.get(task.type, "other"),
            task=task.type,
            node=task.node,
            entity_id=entity_id,
            guest=guest,
            started_at=task.start,
            ended_at=task.end,
            result=task.result,
            detail=detail,
            runs=[] if task.vmid is not None else runs,
        )


#: The task types after which a VMID is another guest, or has other content.
_NEW_GUEST = frozenset({"qmdestroy", "vzdestroy", "qmcreate", "vzcreate", "qmrestore", "vzrestore"})


def _new_since(vmid: int, tasks: list[_Task]) -> datetime | None:
    """When the VMID last got another guest: backups from before are not of this one."""
    return max(
        (
            task.start
            for task in tasks
            if task.vmid == vmid and task.type in _NEW_GUEST and task.result != "failed"
        ),
        default=None,
    )


@dataclass
class _File:
    """One backup file. ``kind`` is ``vm`` or ``lxc``, ``None`` when the listing does not say."""

    storage: str
    kind: str | None
    made: datetime
    size: int | None
    #: Proxmox Backup Server checked it and found errors.
    broken: bool


_FILE_KINDS = {"qemu": "vm", "vm": "vm", "lxc": "lxc", "ct": "lxc"}
_FILE_KIND = re.compile(r"(?:/vzdump-|:backup/)(qemu|lxc|vm|ct)[-/]")


def _file(raw: dict[str, Any], storage: str) -> _File | None:
    made = _time(raw.get("ctime"))
    if made is None:
        return None
    match = _FILE_KIND.search(str(raw.get("volid", "")))
    kind = _FILE_KINDS.get(str(raw.get("subtype") or (match[1] if match else "")))
    check = raw.get("verification")
    broken = isinstance(check, dict) and check.get("state") == "failed"
    return _File(storage, kind, made, _number(raw.get("size")), broken)


def _made_by(run: BackupRun, file: _File) -> bool:
    """Whether ``run`` made ``file``: the time of a file is the start of its backup."""
    slack = timedelta(minutes=2)
    end = run.ended_at or run.started_at
    return run.ok and run.started_at - slack <= file.made <= end + slack


_UNVERIFIED = "Proxmox Backup Server found errors when it verified this backup"


def _enabled(job: dict[str, Any]) -> bool:
    return _flag(job.get("enabled")) is not False


def _covers(job: dict[str, Any], vmid: int, item: _Item) -> bool:
    """Proxmox's own order: a pool, else a list of guests, else all but the excluded ones."""
    node = job.get("node")
    if node and node != item.attributes["node"]:
        return False
    if job.get("pool"):
        return job["pool"] == item.raw.get("pool")
    if job.get("vmid"):
        return vmid in _ids(job["vmid"])
    return bool(_flag(job.get("all"))) and vmid not in _ids(job.get("exclude"))


def _job(raw: dict[str, Any]) -> BackupJob:
    if raw.get("pool"):
        covers = f"pool {raw['pool']}"
    elif raw.get("vmid"):
        covers = ", ".join(str(vmid) for vmid in sorted(_ids(raw["vmid"])))
    else:
        left_out = ", ".join(str(vmid) for vmid in sorted(_ids(raw.get("exclude"))))
        covers = f"all but {left_out}" if left_out else "all guests"
    if raw.get("node"):
        covers += f" on {raw['node']}"
    return BackupJob(
        id=_short(str(raw.get("id", ""))) or "job",
        enabled=_enabled(raw),
        schedule=_text(raw.get("schedule")),
        storage=_text(raw.get("storage")),
        next_run=_time(raw.get("next-run")),
        covers=_short(covers) or "",
    )
