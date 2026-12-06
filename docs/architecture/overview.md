# Overview

<!-- Keep this page short (about 1,500 tokens, one screen or two). It is the first thing an agent reads. Update it when a
module is added, moved or removed; details belong in area pages (docs/architecture/<area>.md) and decisions in
docs/decisions/. For symbols and files, agents run `repo-map`; do not copy its output here. -->

## What this repository is

One or two sentences: what it does and for whom.

## Module map

| Path | Responsibility | Talks to |
|---|---|---|
| `src/<module>/` | what it owns | which modules or services |
| `tests/` | test projects and what they cover | |

## Main flows

1. A request or job enters at ... and goes through ... to ...

## Boundaries and rules

- What must not depend on what; where data is owned; external services and how they are reached.

## Where to look next

- Area pages: `docs/architecture/<area>.md`
- Decisions: `docs/decisions/README.md` (index)
- Map of files and symbols: `repo-map --repo <repo> --path <area>/`
