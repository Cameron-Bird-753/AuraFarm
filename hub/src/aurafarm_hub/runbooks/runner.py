"""Walk a runbook for one service (``docs/architecture/runbooks-spec.md`` section 4)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from time import monotonic
from typing import Literal, Protocol

from aurafarm_hub.checks import Kind, Outcome, Target
from aurafarm_hub.inventory import Inventory, Service

from .models import Runbook, Step
from .targets import Gap, HostProbe, Item, Probe, find_targets, left_out, names

#: Seconds one run may take in total.
RUN_SECONDS = 30.0
#: Runs that may go on at once.
MAX_RUNS = 2

LinkState = Literal["pass", "warn", "fail", "not_checked"]
StepState = Literal["pass", "warn", "fail", "partial", "not_checked", "manual"]

_logger = logging.getLogger("aurafarm_hub.runbooks")
_OUT_OF_TIME = "the time for this run was up"
_BROKEN_CHECK = "the check itself had an error; the hub's log says more"
_REFUSED = "Connection refused"


class Answer(Protocol):
    """What the hub's check function returns."""

    @property
    def outcome(self) -> Outcome: ...
    @property
    def detail(self) -> str: ...
    @property
    def duration_ms(self) -> int: ...


#: Runs one check on a service id and its target.
Perform = Callable[[str, Target], Awaitable[Answer]]


@dataclass(frozen=True)
class Link:
    """One line of a step: what was looked at and what came back."""

    service: str | None
    name: str
    check: Kind
    port: int | None
    state: LinkState
    detail: str
    duration_ms: int | None = None


@dataclass(frozen=True)
class StepResult:
    """One step of a run. ``next`` is None at the end; ``late`` when the time was up in it."""

    id: str
    state: StepState
    text: str | None
    next: str | None
    links: tuple[Link, ...] = ()
    note: str | None = None
    late: bool = False


@dataclass(frozen=True)
class RunResult:
    """The steps that were walked, in order."""

    steps: tuple[StepResult, ...]
    timed_out: bool


def step_state(links: tuple[Link, ...], *, one_is_enough: bool = False) -> StepState:
    """The state of a step: a link that was not checked never counts as passed.

    With ``one_is_enough`` the links stand in for each other, as two DNS servers do: the
    step is broken only when all of them are.
    """
    states = {link.state for link in links}
    if one_is_enough and "fail" in states and len(states) > 1:
        return "partial" if "not_checked" in states else "warn"
    if "fail" in states:
        return "fail"
    if "not_checked" in states:
        return "not_checked" if states == {"not_checked"} else "partial"
    return "warn" if "warn" in states else "pass"


async def _check(probe: Probe, kind: Kind, perform: Perform) -> Link:
    answer = await perform(probe.service.id, probe.target)
    return Link(
        probe.service.id,
        probe.name,
        kind,
        probe.target.port,
        answer.outcome,
        answer.detail,
        answer.duration_ms,
    )


async def _check_machine(item: HostProbe, kind: Kind, perform: Perform) -> Link:
    """A machine is up when any of its ports accepts, or refuses."""
    links = await asyncio.gather(*(_check(probe, kind, perform) for probe in item.probes))
    took = max(link.duration_ms or 0 for link in links)
    for link in links:
        if link.state != "fail" or link.detail == _REFUSED:
            said = "refused the connection" if link.state == "fail" else "accepts connections"
            detail = f"It is up: port {link.port} ({link.name}) {said}"
            return Link(None, item.name, kind, link.port, "pass", detail, took)
    ports = ", ".join(str(link.port) for link in links)
    return Link(None, item.name, kind, None, "fail", f"No answer on port {ports}", took)


def _not_checked(item: Item, kind: Kind, reason: str) -> Link:
    service = item.service if isinstance(item, Gap) else None
    if isinstance(item, Probe):
        service = item.service.id
    return Link(service, item.name, kind, None, "not_checked", reason)


async def _run_step(
    step: Step, kind: Kind, items: list[Item], perform: Perform, deadline: float
) -> tuple[tuple[Link, ...], bool]:
    """The lines of a step in the order of ``items``, and whether the time was up."""
    tasks: dict[int, asyncio.Task[Link]] = {}
    for place, item in enumerate(items):
        if isinstance(item, Probe):
            tasks[place] = asyncio.create_task(_check(item, kind, perform))
        elif isinstance(item, HostProbe):
            tasks[place] = asyncio.create_task(_check_machine(item, kind, perform))
    late: set[asyncio.Task[Link]] = set()
    try:
        if tasks:
            _, late = await asyncio.wait(tasks.values(), timeout=max(0.0, deadline - monotonic()))
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)

    links: list[Link] = []
    for place, item in enumerate(items):
        if isinstance(item, Gap):
            links.append(_not_checked(item, kind, item.reason))
        elif tasks[place] in late:
            links.append(_not_checked(item, kind, _OUT_OF_TIME))
        elif tasks[place].cancelled():
            links.append(_not_checked(item, kind, _BROKEN_CHECK))
        elif (error := tasks[place].exception()) is not None:
            _logger.error("runbook step %s failed", step.id, exc_info=error)
            links.append(_not_checked(item, kind, _BROKEN_CHECK))
        else:
            links.append(tasks[place].result())
    return tuple(links), bool(late)


def _result(runbook: Runbook, step: Step, links: tuple[Link, ...]) -> StepResult:
    state = step_state(links, one_is_enough=step.target == "dns")
    if state == "fail":
        return StepResult(step.id, state, step.fail.text, runbook.after(step, "fail"), links)
    if state == "warn":
        text = (step.warn or step.passed).text
        return StepResult(step.id, state, text, runbook.after(step, "warn"), links)
    if state == "pass":
        return StepResult(step.id, state, step.passed.text, runbook.after(step, "pass"), links)
    return StepResult(step.id, state, None, runbook.after_unknown(step), links)


async def run(
    runbook: Runbook,
    service: Service,
    inventory: Inventory,
    perform: Perform,
    *,
    start: str | None = None,
    only: bool = False,
) -> RunResult:
    """Walk from ``start`` (the first step when None) to the end, or run that step ``only``."""
    deadline = monotonic() + RUN_SECONDS
    results: list[StepResult] = []
    current = start if start is not None else runbook.steps[0].id
    while current is not None:
        step = runbook.steps[runbook.place(current)]
        late = False
        if step.check is None or step.target is None:
            result = StepResult(step.id, "manual", None, runbook.after_unknown(step))
        else:
            items = find_targets(inventory, runbook, service, step.check, step.target)
            links, late = await _run_step(step, step.check, items, perform, deadline)
            elsewhere = left_out(inventory, runbook, service, step.target)
            note = (
                f"Left out, as they have their own step: {names(elsewhere)}" if elsewhere else None
            )
            result = replace(_result(runbook, step, links), note=note, late=late)
        results.append(result)
        if late:
            return RunResult(tuple(results), timed_out=True)
        if only:
            break
        current = result.next
    return RunResult(tuple(results), timed_out=False)
