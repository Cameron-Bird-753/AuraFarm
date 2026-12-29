"""The case record and its SQL, used by :class:`aurafarm_hub.store.Store`."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

CaseStatus = Literal["open", "resolved"]

#: Editable fields, as named by the API, and their columns.
COLUMNS = {
    "title": "title",
    "service": "service_id",
    "status": "status",
    "symptoms": "symptoms",
    "root_cause": "root_cause",
    "resolution": "resolution",
    "checks": "checks",
}

SELECT = (
    "SELECT id, title, service_id, status, symptoms, root_cause, resolution, "
    "opened_at, resolved_at, checks FROM cases"
)


class Case(BaseModel):
    """One stored troubleshooting case."""

    model_config = ConfigDict(extra="forbid")

    id: int
    title: str
    service: str
    status: CaseStatus
    symptoms: str
    root_cause: str
    resolution: str
    opened_at: datetime
    resolved_at: datetime | None
    checks: list[str]


def case_from_row(row: Sequence[object]) -> Case:
    """Build a :class:`Case` from a :data:`SELECT` row."""
    values = dict(
        zip(
            (
                "id",
                "title",
                "service",
                "status",
                "symptoms",
                "root_cause",
                "resolution",
                "opened_at",
                "resolved_at",
                "checks",
            ),
            row,
            strict=True,
        )
    )
    values["checks"] = json.loads(str(values["checks"]))
    return Case.model_validate(values)


def like_pattern(text: str) -> str:
    """``text`` as a ``LIKE`` pattern matching it literally (escape ``\\``)."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
