"""Log lines: search, groups of similar lines, and the state of the feed. Admins only.

The guard refuses everybody else (``api/guard.py``). See ``docs/architecture/logs-spec.md``
section 7.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime

from aurafarm_hub.logs.collector import from_ms, to_ms
from aurafarm_hub.logs.feed import LogFeed
from aurafarm_hub.logs.parse import SEVERITIES
from aurafarm_hub.store.logs import (
    MAX_GROUPS,
    LogFilter,
    LogLine,
    LogStoreError,
    SearchTimeout,
)

router = APIRouter()

Severity = Literal["critical", "error", "warning", "info", "debug"]

#: ``<received_ms>-<id>``, both small enough for SQLite.
CURSOR_PATTERN = r"^[0-9]{1,15}-[0-9]{1,18}$"


def _feed(request: Request) -> LogFeed:
    feed: LogFeed | None = request.app.state.logs
    if feed is None:
        raise HTTPException(status_code=503, detail="store not open")
    return feed


@contextmanager
def _search_errors() -> Iterator[None]:
    try:
        yield
    except SearchTimeout:
        detail = "the search took too long, choose a shorter time"
        raise HTTPException(status_code=503, detail=detail) from None
    except LogStoreError:
        detail = "the database did not answer, try again"
        raise HTTPException(status_code=503, detail=detail) from None


def _filter(
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    service: str | None = Query(None, max_length=200),
    host: str | None = Query(None, max_length=200),
    severity: Severity | None = None,
    # SQLite ends a LIKE pattern at a NUL, so it would match everything.
    q: str = Query("", max_length=200, pattern=r"^[^\x00]*$"),
) -> LogFilter:
    return LogFilter(
        since_ms=None if since is None else to_ms(since),
        until_ms=None if until is None else to_ms(until),
        service=service,
        host=host,
        severity=None if severity is None else SEVERITIES.index(severity),
        text=q,
    )


Wanted = Annotated[LogFilter, Depends(_filter)]


def _time(milliseconds: int) -> str:
    return from_ms(milliseconds).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _line(line_id: int, line: LogLine) -> dict[str, Any]:
    return {
        "id": line_id,
        "received_at": _time(line.received_ms),
        "claimed_at": line.claimed_at,
        "source": line.source,
        "sender": line.sender,
        "claimed_host": line.claimed_host,
        "host": line.host,
        "service": line.service,
        "app": line.app,
        "severity": SEVERITIES[line.severity],
        "text": line.text,
    }


@router.get("/api/logs")
def list_logs(
    request: Request,
    wanted: Wanted,
    limit: int = Query(100, ge=1, le=200),
    before: str | None = Query(None, pattern=CURSOR_PATTERN),
) -> dict[str, Any]:
    """Return lines, newest first, and where the next page begins."""
    feed = _feed(request)
    cursor: tuple[int, int] | None = None
    if before is not None:
        received, _, line_id = before.partition("-")
        cursor = (int(received), int(line_id))
    with _search_errors():
        rows = feed.store.search(wanted, limit + 1, cursor)
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return {
        "lines": [_line(*row) for row in page],
        "next": None if last is None else f"{last[1].received_ms}-{last[0]}",
    }


@router.get("/api/logs/groups")
def group_logs(request: Request, wanted: Wanted) -> dict[str, Any]:
    """Return groups of similar lines, largest first."""
    feed = _feed(request)
    with _search_errors():
        groups = feed.store.groups(wanted, MAX_GROUPS + 1)
    return {
        "groups": [
            {
                "count": group.count,
                "first_at": _time(group.first_ms),
                "last_at": _time(group.newest.received_ms),
                "host": group.newest.host,
                "service": group.newest.service,
                "app": group.newest.app,
                "severity": SEVERITIES[group.newest.severity],
                "source": group.newest.source,
                "text": group.newest.text,
            }
            for group in groups[:MAX_GROUPS]
        ],
        "more": len(groups) > MAX_GROUPS,
    }


@router.get("/api/logs/status")
def log_status(request: Request) -> dict[str, Any]:
    """Return the receiver's state, the counters and the names to filter by."""
    feed = _feed(request)
    with _search_errors():
        return feed.status()
