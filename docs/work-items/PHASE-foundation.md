# Phase: foundation

Owner: developer. Agents: read only.

Status: done
Kind: feature
Name: The First Furrow
Plain: hub core, adapter contract, demo homelab and a first UI page

Goal: The hub runs locally in demo mode: it loads the YAML inventory and adapters through contract v1, reads secrets through a provider interface, and serves health and service data over REST; a React page lists the services with their health. Roadmap milestone 1 (`docs/architecture/roadmap.md`, "Milestones"); decisions `docs/decisions/stack.md`, `sqlite-first.md`, `yaml-inventory.md`.

| Task (envelope ID or slug) | Agent | State | SHA / PR | Notes for the next session |
|---|---|---|---|---|
| af-1000-hub-skeleton | dsh | todo | | |
| af-1001-contract | dsh | todo | | |
| af-1002-demo-adapter | dsh | todo | | |
| af-1003-inventory | dsh | todo | | |
| af-1004-services-api | dsh | todo | | |
| af-1005-secrets | dsh | todo | | |
| af-1006-ui-shell | dsh | todo | | |
| af-1007-ui-services | dsh | todo | | |

Decisions made in this phase: `docs/decisions/stack.md`, `docs/decisions/sqlite-first.md`, `docs/decisions/yaml-inventory.md`
Open questions: licence (before any public release).
Battle af-m1-foundation done: PRs #10, #11, #12, #13, #14, #15
Battle af-m2-ui done: PRs #21, #22, #23
