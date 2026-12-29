"""Troubleshooting cases: list, read, create and edit. There is no delete.

See ``docs/architecture/hub-api-spec.md`` section 4.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from aurafarm_hub.store import Case, CaseStatus, Store

router = APIRouter()


def _storable(value: str) -> str:
    """Refuse lone surrogates: SQLite and JSON cannot encode them."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("text is not valid Unicode") from None
    return value


_text = AfterValidator(_storable)
Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), _text
]
ServiceId = Annotated[str, StringConstraints(max_length=200), _text]
LongText = Annotated[str, StringConstraints(max_length=4000), _text]
CheckLines = Annotated[
    list[Annotated[str, StringConstraints(max_length=1000), _text]], Field(max_length=50)
]

#: Largest id SQLite can hold.
CaseId = Annotated[int, Field(ge=1, le=2**63 - 1)]


class NewCase(BaseModel):
    """Body of ``POST /api/cases``."""

    model_config = ConfigDict(extra="forbid")

    title: Title
    service: ServiceId
    status: CaseStatus = "open"
    symptoms: LongText = ""
    root_cause: LongText = ""
    resolution: LongText = ""
    checks: CheckLines = Field(default_factory=list)


class CasePatch(BaseModel):
    """Body of ``PATCH /api/cases/{id}``: only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    service: ServiceId | None = None
    status: CaseStatus | None = None
    symptoms: LongText | None = None
    root_cause: LongText | None = None
    resolution: LongText | None = None
    checks: CheckLines | None = None

    @model_validator(mode="after")
    def _no_nulls(self) -> CasePatch:
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("a field cannot be null")
        return self


def _store(request: Request) -> Store:
    store: Store | None = request.app.state.store
    if store is None:
        raise HTTPException(status_code=503, detail="store not open")
    return store


def _check_service(request: Request, service_id: str) -> None:
    try:
        request.app.state.inventory.service(service_id)
    except KeyError:
        raise HTTPException(status_code=422, detail="unknown service") from None


def _payload(case: Case) -> dict[str, Any]:
    return case.model_dump(mode="json")


@router.get("/api/cases")
def list_cases(
    request: Request,
    q: str = Query("", max_length=200),
    status: CaseStatus | None = None,
    limit: int = Query(50, ge=1, le=200),
) -> list[dict[str, Any]]:
    """Return cases, newest first, optionally filtered by text and status."""
    return [_payload(case) for case in _store(request).list_cases(q, status, limit)]


@router.get("/api/cases/{case_id}")
def get_case(case_id: CaseId, request: Request) -> dict[str, Any]:
    """Return one case; unknown ids are a 404."""
    case = _store(request).get_case(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="unknown case")
    return _payload(case)


@router.post("/api/cases", status_code=201)
def create_case(body: NewCase, request: Request) -> dict[str, Any]:
    """Open a case for an inventory service."""
    store = _store(request)
    _check_service(request, body.service)
    return _payload(store.create_case(body.model_dump(), datetime.now(UTC)))


@router.patch("/api/cases/{case_id}")
def update_case(case_id: CaseId, body: CasePatch, request: Request) -> dict[str, Any]:
    """Change the fields sent; resolving and reopening keep ``resolved_at`` right."""
    store = _store(request)
    changes = body.model_dump(exclude_unset=True)
    if "service" in changes:
        _check_service(request, changes["service"])
    case = store.update_case(case_id, changes, datetime.now(UTC))
    if case is None:
        raise HTTPException(status_code=404, detail="unknown case")
    return _payload(case)
