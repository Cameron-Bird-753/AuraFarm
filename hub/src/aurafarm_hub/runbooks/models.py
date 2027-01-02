"""What a runbook file may hold (``docs/architecture/runbooks-spec.md`` section 2)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from aurafarm_hub.checks import Kind

TargetName = Literal["service", "address", "host", "dns", "proxy", "dependencies", "dependents"]
Branch = Literal["pass", "warn", "fail"]
#: What a result says about the problem: nothing is wrong here, it shows but its cause is
#: further on, or this is the cause.
Finding = Literal["fine", "symptom", "cause"]

#: The buttons of a manual step that names no others.
ANSWERS = {"pass": "This is fine", "fail": "There is a problem"}

#: The ``next`` that ends a runbook.
STOP = "stop"
MAX_STEPS = 30

StepId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class _Model(BaseModel):
    """Reject unknown fields, so a typo, or an attempt at a command, is an error."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Outcome(_Model):
    """What a result means, and the step after it. None stands for the default of the branch."""

    text: LongText
    next: StepId | None = None
    finding: Finding | None = None
    answer: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
    ] | (None) = None


class Step(_Model):
    """One step: a check on an inventory target, or something the person looks at."""

    id: StepId
    title: ShortText
    about: LongText
    manual: LongText | None = None
    check: Kind | None = None
    target: TargetName | None = None
    passed: Outcome = Field(alias="pass")
    warn: Outcome | None = None
    fail: Outcome

    @field_validator("id")
    @classmethod
    def _not_stop(cls, value: str) -> str:
        if value == STOP:
            raise ValueError("'stop' ends a runbook, so it cannot be the id of a step")
        return value

    @model_validator(mode="after")
    def _one_kind(self) -> Step:
        if self.manual is not None:
            if self.check is not None or self.target is not None or self.warn is not None:
                raise ValueError("a manual step has no check, target or warn")
        elif self.check is None or self.target is None:
            raise ValueError("a step needs either 'manual', or both 'check' and 'target'")
        elif any(item is not None and item.answer for item in (self.passed, self.warn, self.fail)):
            raise ValueError("only a manual step has an answer")
        elif self.target != "service" and self.check != "port":
            raise ValueError(f"the target '{self.target}' can only have the check 'port'")
        return self


class Runbook(_Model):
    """A validated runbook; ``id`` is the name of its file."""

    id: StepId
    title: ShortText
    summary: LongText
    finish: LongText
    steps: tuple[Step, ...] = Field(min_length=1, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def _steps_lead_on(self) -> Runbook:
        """Every ``next`` names a later step, so that no runbook can go round in circles."""
        places: dict[str, int] = {}
        for place, step in enumerate(self.steps):
            if step.id in places:
                raise ValueError(f"step '{step.id}' is there twice")
            places[step.id] = place
        for place, step in enumerate(self.steps):
            for name, outcome in (("pass", step.passed), ("warn", step.warn), ("fail", step.fail)):
                target = None if outcome is None else outcome.next
                if target is None or target == STOP:
                    continue
                if target not in places:
                    raise ValueError(f"step '{step.id}': {name}.next: no step '{target}'")
                if places[target] <= place:
                    raise ValueError(
                        f"step '{step.id}': {name}.next: '{target}' is not a later step"
                    )
        return self

    def place(self, step_id: str) -> int:
        """Where a step is; raise ``KeyError`` when there is none with this id."""
        for place, step in enumerate(self.steps):
            if step.id == step_id:
                return place
        raise KeyError(step_id)

    def following(self, step: Step) -> str | None:
        """The step after ``step`` in the file, or None at the end."""
        place = self.place(step.id) + 1
        return self.steps[place].id if place < len(self.steps) else None

    def finding(self, step: Step, branch: Branch) -> Finding:
        """What a result says about the problem: a fail is the cause unless the file differs."""
        outcome = {"pass": step.passed, "warn": step.warn or step.passed, "fail": step.fail}[branch]
        return outcome.finding or ("cause" if branch == "fail" else "fine")

    def after(self, step: Step, branch: Branch) -> str | None:
        """The step a result leads to, or None for the end."""
        outcome = step.fail if branch == "fail" else step.passed
        if branch == "warn" and step.warn is not None:
            outcome = step.warn
        if outcome.next is None:
            return None if branch == "fail" else self.following(step)
        return None if outcome.next == STOP else outcome.next

    def after_unknown(self, step: Step) -> str | None:
        """Where to go on while the result of ``step`` is not known."""
        if step.manual is None:
            return self.following(step)
        answers = {self.after(step, "pass"), self.after(step, "fail")} - {None}
        return min(answers, key=self.place, default=None)  # type: ignore[arg-type]
