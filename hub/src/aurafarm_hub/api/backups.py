"""Backups per guest and the change timeline (``docs/architecture/backups-spec.md``).

Both are built from the same cached ``activity()`` reading. A state says what is known:
"none found" needs a history that was read completely, else it is "not known".
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from aurafarm_sdk.activity import Activity, BackupRun, Change, GuestBackups, GuestRun
from aurafarm_sdk.fixtures import redact_text
from aurafarm_sdk.models import ErrorCode
from fastapi import APIRouter, Request

from aurafarm_hub.activity import ActivityReader
from aurafarm_hub.inventory import Inventory

router = APIRouter()

#: Changes in one answer, newest first.
MAX_CHANGES = 500

#: How far the clock of a node may be ahead.
CLOCK_SLACK = timedelta(minutes=5)

_Redact = Callable[[str], str]


def backup_state(guest: GuestBackups, now: datetime, max_age: timedelta) -> str:
    """Return ``fine``, ``old``, ``failed``, ``never`` or ``unknown`` for one guest."""
    good, failed = guest.last_good, guest.last_failed
    if any(run is not None and run.started_at > now + CLOCK_SLACK for run in (good, failed)):
        return "unknown"  # the clock of the node is wrong, so no age can be trusted
    if failed is not None and (good is None or failed.started_at > good.started_at):
        return "failed"
    if good is not None:
        if now - _when(good) <= max_age:
            return "fine"
        return "old" if guest.complete else "unknown"
    reaches = guest.history_from is not None and guest.history_from <= now - max_age
    return "never" if guest.complete and (guest.files_listed or reaches) else "unknown"


def _when(run: BackupRun) -> datetime:
    return run.ended_at or run.started_at


def _services(inventory: Inventory) -> dict[str, list[dict[str, str]]]:
    """Map a guest to the services it is, or that run on the inventory host it is."""
    hosts = {host.id: host.entity for host in inventory.hosts}
    found: dict[str, list[dict[str, str]]] = {}
    for service in inventory.services:
        for entity in {service.entity, hosts.get(service.host)} - {None}:
            found.setdefault(entity, []).append({"id": service.id, "name": service.name})
    return found


def _redactor(request: Request) -> _Redact:
    registry = request.app.state.registry
    return lambda text: redact_text(registry.redact(text))


def _clean(value: Any, redact: _Redact) -> Any:
    """Redact every string of an answer: task results and names come from the service."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_clean(item, redact) for item in value]
    if isinstance(value, dict):
        return {key: _clean(item, redact) for key, item in value.items()}
    return value


async def _read(
    request: Request,
) -> tuple[dict[str, Activity], list[dict[str, str]], list[dict[str, Any]]]:
    """Return the readings by instance, the instances that failed, and what was not readable."""
    reader: ActivityReader = request.app.state.activity
    answers = await reader.read_all()
    readings = {k: answer for k, answer in answers.items() if not isinstance(answer, ErrorCode)}
    errors = [
        {"instance": key, "reason": answer.value}
        for key, answer in answers.items()
        if isinstance(answer, ErrorCode)
    ]
    gaps = [
        {"instance": key, **gap.model_dump()}
        for key, reading in readings.items()
        for gap in reading.gaps
    ]
    return readings, errors, gaps


def _guest_row(
    key: str,
    guest: GuestBackups,
    services: dict[str, list[dict[str, str]]],
    now: datetime,
    max_age: timedelta,
) -> dict[str, Any]:
    good, failed = guest.last_good, guest.last_failed
    return {
        "id": guest.entity_id,
        "name": guest.name,
        "kind": guest.kind,
        "node": guest.node,
        "instance": key,
        "template": guest.template,
        "services": services.get(guest.entity_id, []),
        "job": guest.job,
        "state": backup_state(guest, now, max_age),
        "last_good": None if good is None else {"at": _when(good), "size_bytes": good.size_bytes},
        "last_failed": None if failed is None else {"at": _when(failed), "reason": failed.reason},
        "history_from": guest.history_from,
    }


def _job_failures(key: str, reading: Activity) -> list[dict[str, Any]]:
    """Return, per node, the newest backup job when it failed and named no guest."""
    newest: dict[str, Change] = {}
    for change in reading.changes:
        if change.kind != "backup" or change.guest is not None or change.ended_at is None:
            continue
        seen = newest.get(change.node)
        if seen is None or change.started_at > seen.started_at:
            newest[change.node] = change
    return [
        {"instance": key, "node": node, "at": change.ended_at, "reason": change.detail}
        for node, change in sorted(newest.items())
        if change.result == "failed" and not change.runs
    ]


@router.get("/api/backups")
async def get_backups(request: Request) -> dict[str, Any]:
    """Return the backup state of every guest, the jobs and the storages for backups."""
    readings, errors, gaps = await _read(request)
    services = _services(request.app.state.inventory)
    days: float = request.app.state.settings.backup_max_age_days
    now = datetime.now(UTC)
    answer = {
        "max_age_days": days,
        "checked_at": now,
        "guests": [
            _guest_row(key, guest, services, now, timedelta(days=days))
            for key, reading in readings.items()
            for guest in reading.guests
        ],
        "jobs": [
            {"instance": key, **job.model_dump()}
            for key, reading in readings.items()
            for job in reading.jobs
        ],
        "job_failures": [
            failure for key, reading in readings.items() for failure in _job_failures(key, reading)
        ],
        "storages": [
            {"instance": key, **storage.model_dump()}
            for key, reading in readings.items()
            for storage in reading.storages
        ],
        "gaps": gaps,
        "errors": errors,
    }
    return _clean(answer, _redactor(request))


def _run_row(run: GuestRun, services: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    return {
        "guest": {"id": run.entity_id, "name": run.name},
        "services": services.get(run.entity_id or "", []),
        "started_at": run.started_at,
        "ended_at": run.ended_at,
        "result": run.result,
        "detail": run.detail,
    }


def _change_row(
    key: str, change: Change, services: dict[str, list[dict[str, str]]]
) -> dict[str, Any]:
    guest = None if change.guest is None else {"id": change.entity_id, "name": change.guest}
    return {
        "id": f"{key}/{change.id}",
        "instance": key,
        "node": change.node,
        "kind": change.kind,
        "task": change.task,
        "guest": guest,
        "services": services.get(change.entity_id or "", []),
        "started_at": change.started_at,
        "ended_at": change.ended_at,
        "result": change.result,
        "detail": change.detail,
        "runs": [_run_row(run, services) for run in change.runs],
    }


@router.get("/api/changes")
async def get_changes(request: Request) -> dict[str, Any]:
    """Return the recent tasks of every instance, newest first."""
    readings, errors, gaps = await _read(request)
    services = _services(request.app.state.inventory)
    rows = [
        _change_row(key, change, services)
        for key, reading in readings.items()
        for change in reading.changes
    ]
    rows.sort(key=lambda row: row["started_at"], reverse=True)
    answer = {
        "changes": rows[:MAX_CHANGES],
        "total": len(rows),
        "history": [
            {"instance": key, "from": reading.changes_from} for key, reading in readings.items()
        ],
        "gaps": [gap for gap in gaps if gap["area"] in ("tasks", "logs", "rights", "guests")],
        "errors": errors,
    }
    return _clean(answer, _redactor(request))
