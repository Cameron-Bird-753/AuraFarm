# Playbook: create a handoff to another agent

Use when part of the work belongs to the other agent. Task type goes first in the title and body (`implement`, `investigate` or `review`, e.g. `[review] ...`, `type: review`); for reviews see `review-task.md`. The recipient starts with no memory of your session: the envelope must stand alone.

```bash
agent-bus submit --to <dsh|claude> --repo <repo> \
  --title "<short outcome>" \
  --body "<what, why, scope in/out, tests to run>" \
  --acceptance "C1 <observable criterion>
C2 <observable criterion>" \
  --branch agent/<recipient>/<task> --base origin/main \
  --context "<paths, commit hashes>"
```

## Acceptance criteria

Give every criterion an ID: `C1`, `C2`, ... one per line, each observable and checkable on its own (a test that passes, a command and its output, a file that exists or is untouched). The recipient reports each ID as verified / partial / blocked with evidence (`finish-task.md`); the reviewer grades each ID (`review-task.md`). Keep the IDs stable in fix rounds; a step's `done when` may name them (`done when: C2`).

## Phase

If the task belongs to a phase (`docs/work-items/PHASE-<name>.md`), make the first line of the body `Phase: <name>` (the file name without `PHASE-` and `.md`). The recipient copies it into the `Phase` commit trailer (`finish-task.md`). Leave the line out when there is no phase.

## Steps inside a task

A task is one handoff and may hold several numbered **steps** that share files or ideas, so the recipient reads them once. Put them in the body:

```
Steps:
1. <what> - done when: <observable check>
2. <what> - done when: <observable check>
```

- Group steps that touch the same files or ideas. Start a new task when the files change or the context gets large (a heuristic: tune it from real runs).
- Keep each task reviewable: one task is one branch and one review.
- Always list `docs/architecture/` and `docs/decisions/` as in scope next to the code paths, so design notes can be written in the same branch.

No secrets in the envelope. Commit your own work first if the recipient needs it; the recipient reads it from the shared repository by SHA.

## Handoff quality checklist

- [ ] What outcome is required?
- [ ] Why is it needed?
- [ ] Which repository and base commit/branch?
- [ ] Which paths or components are in scope?
- [ ] What is explicitly out of scope?
- [ ] What tests or checks prove completion (acceptance criteria `C1`, `C2`, ...)?
- [ ] What branch should the recipient use?
- [ ] Which phase (first body line `Phase: <name>`), if any?
- [ ] Any dependency on another agent's branch or PR?
- [ ] Expected deliverable: code, tests, review, design or investigation?

Avoid vague requests ("finish the backend"). Break them into bounded tasks. Keep one task per envelope.
