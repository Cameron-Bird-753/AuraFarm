"""Guided runbooks: list, read and run. See ``docs/architecture/runbooks-spec.md`` section 5."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial
from time import monotonic
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from aurafarm_hub.api.checks import perform
from aurafarm_hub.inventory import Inventory
from aurafarm_hub.runbooks import Library, Runbook, RunResult, Step, run
from aurafarm_hub.runbooks.models import ANSWERS, Branch

router = APIRouter()


class RunRequest(BaseModel):
    """Body of a run. There is deliberately no address, port or check in it."""

    model_config = ConfigDict(extra="forbid")

    service: str = Field(max_length=200)
    step: str | None = Field(default=None, max_length=40)
    start: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _one_of(self) -> RunRequest:
        if self.step is not None and self.start is not None:
            raise ValueError("send step or start, not both")
        return self


def _runbook(request: Request, runbook_id: str) -> Runbook:
    library: Library = request.app.state.runbooks
    runbook = library.runbooks.get(runbook_id)
    if runbook is None:
        raise HTTPException(status_code=404, detail="unknown runbook")
    return runbook


def _branch(runbook: Runbook, step: Step, branch: Branch) -> dict[str, Any] | None:
    """One result of a step with every default filled in."""
    outcome = {"pass": step.passed, "warn": step.warn, "fail": step.fail}[branch]
    if outcome is None:
        return None
    return {
        "text": outcome.text,
        "next": runbook.after(step, branch),
        "finding": runbook.finding(step, branch),
        "answer": None if step.manual is None else outcome.answer or ANSWERS[branch],
    }


def _step(runbook: Runbook, step: Step) -> dict[str, Any]:
    return {
        "id": step.id,
        "title": step.title,
        "about": step.about,
        "manual": step.manual,
        "check": step.check,
        "target": step.target,
        "pass": _branch(runbook, step, "pass"),
        "warn": _branch(runbook, step, "warn"),
        "fail": _branch(runbook, step, "fail"),
        "unknown_next": runbook.after_unknown(step),
    }


async def _gone(request: Request) -> None:
    """Return when the client has hung up. The body must have been read."""
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _until_gone(request: Request, work: Coroutine[Any, Any, RunResult]) -> RunResult | None:
    """Do ``work``, or drop it (None) as soon as nobody waits for the answer."""
    running = asyncio.create_task(work)
    gone = asyncio.create_task(_gone(request))
    try:
        await asyncio.wait({running, gone}, return_when=asyncio.FIRST_COMPLETED)
        return running.result() if running.done() else None
    finally:
        for task in (running, gone):
            task.cancel()
        await asyncio.gather(running, gone, return_exceptions=True)


@router.get("/api/runbooks")
def list_runbooks(request: Request) -> dict[str, Any]:
    """Return every runbook that loaded, and the files that did not."""
    library: Library = request.app.state.runbooks
    return {
        "runbooks": [
            {
                "id": item.id,
                "title": item.title,
                "summary": item.summary,
                "steps": len(item.steps),
            }
            for item in library.runbooks.values()
        ],
        "errors": [asdict(error) for error in library.errors],
    }


@router.get("/api/runbooks/{runbook_id}")
def get_runbook(runbook_id: str, request: Request) -> dict[str, Any]:
    """Return one runbook with its steps."""
    runbook = _runbook(request, runbook_id)
    return {
        "id": runbook.id,
        "title": runbook.title,
        "summary": runbook.summary,
        "finish": runbook.finish,
        "steps": [_step(runbook, step) for step in runbook.steps],
    }


@router.post("/api/runbooks/{runbook_id}/run")
async def run_runbook(runbook_id: str, body: RunRequest, request: Request) -> Any:
    """Walk the runbook for an inventory service, or run one step of it."""
    runbook = _runbook(request, runbook_id)
    inventory: Inventory = request.app.state.inventory
    try:
        service = inventory.service(body.service)
    except KeyError:
        raise HTTPException(status_code=404, detail="unknown service") from None
    first = body.step if body.step is not None else body.start
    if first is not None and all(step.id != first for step in runbook.steps):
        raise HTTPException(status_code=422, detail="unknown step")

    slots = request.app.state.run_slots
    if slots.locked():
        raise HTTPException(
            status_code=429, detail="other runbooks are running; try again in a moment"
        )
    async with slots:
        started = monotonic()
        checked_at = datetime.now(UTC)
        work = run(
            runbook,
            service,
            inventory,
            partial(perform, request.app),
            start=first,
            only=body.step is not None,
        )
        result = await _until_gone(request, work)
    if result is None:
        return Response(status_code=499)  # Nobody reads it: the client hung up.
    return {
        "runbook": runbook.id,
        "service": service.id,
        "checked_at": checked_at.isoformat(timespec="seconds"),
        "duration_ms": round((monotonic() - started) * 1000),
        "timed_out": result.timed_out,
        "steps": [asdict(step) for step in result.steps],
    }
