"""What an adapter knows about backups and recent changes (``docs/architecture/backups-spec.md``).

``activity()`` returns one :class:`Activity`. Whatever could not be read is listed
in ``gaps``, so "nothing found" is never confused with "not allowed to look".
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

#: How a task ended; ``unknown`` when the service does not say.
Result = Literal["ok", "warning", "failed", "running", "unknown"]

#: Whether a backup job covers a guest.
JobCover = Literal["yes", "none", "disabled", "unknown"]

ChangeKind = Literal[
    "start",
    "stop",
    "restart",
    "migrate",
    "snapshot",
    "backup",
    "restore",
    "create",
    "delete",
    "change",
    "other",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Gap(_Model):
    """Something that could not be read. ``reason`` is ``not_allowed``, ``too_many``,
    ``unexpected_format``, ``not_listed``, ``no_task`` or an error code."""

    area: Literal["guests", "jobs", "tasks", "logs", "files", "rights"]
    where: str | None = None
    reason: str


class BackupRun(_Model):
    """One backup attempt of one guest."""

    started_at: datetime
    ended_at: datetime | None = None
    ok: bool
    reason: str | None = None
    size_bytes: int | None = None


class GuestBackups(_Model):
    """The newest good and the newest failed backup of one guest."""

    entity_id: str
    name: str
    kind: str
    node: str
    template: bool = False
    job: JobCover = "unknown"
    last_good: BackupRun | None = None
    last_failed: BackupRun | None = None
    #: True when nothing newer than ``last_good`` (or nothing at all) went unread.
    complete: bool = False
    #: How far back the task history goes; ``None`` when that is not known.
    history_from: datetime | None = None
    #: True when the backup files of this guest were listed too.
    files_listed: bool = False


class BackupJob(_Model):
    """One scheduled backup job."""

    id: str
    enabled: bool
    schedule: str | None = None
    storage: str | None = None
    next_run: datetime | None = None
    #: What the job covers, in plain words.
    covers: str


class BackupStorage(_Model):
    """A storage that accepts backups."""

    name: str
    node: str
    used_bytes: int | None = None
    total_bytes: int | None = None


class GuestRun(_Model):
    """What a task that covers several guests did to one of them."""

    entity_id: str | None
    name: str
    started_at: datetime
    ended_at: datetime | None = None
    result: Result
    detail: str | None = None


class Change(_Model):
    """One task of the service: a start, a stop, a backup, ..."""

    id: str
    kind: ChangeKind
    #: The service's own name for the task, e.g. ``qmstart``.
    task: str
    node: str
    entity_id: str | None = None
    #: Name of the guest; ``None`` when the task is not about one guest.
    guest: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    result: Result
    detail: str | None = None
    runs: list[GuestRun] = Field(default_factory=list)


class Activity(_Model):
    """Backups and recent changes of one adapter instance."""

    guests: list[GuestBackups] = Field(default_factory=list)
    jobs: list[BackupJob] = Field(default_factory=list)
    storages: list[BackupStorage] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    #: The list of changes has no holes after this time; ``None`` when not known.
    changes_from: datetime | None = None
    gaps: list[Gap] = Field(default_factory=list)
