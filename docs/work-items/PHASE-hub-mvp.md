# Phase: hub-mvp

Owner: developer. Agents: read only.

Status: done
Kind: feature
Name: The Open Marches
Plain: hub reads the real lab read-only: store, history, discovery, live mode, real adapters

Goal: The hub keeps health history and discovered entities in SQLite, proposes inventory changes from discovery (never rewriting YAML), shows topology, history and discovery in the UI, and runs in live mode against the real lab through read-only adapters tested on recorded fixtures. Roadmap milestones 2 and 3 (`docs/architecture/roadmap.md`, "Milestones"); decisions `docs/decisions/sqlite-first.md`, `docs/decisions/yaml-inventory.md`.

| Task (envelope ID or slug) | Agent | State | SHA / PR | Notes for the next session |
|---|---|---|---|---|
| af-1009-store | dsh | todo | | |
| af-1010-health-history | dsh | todo | | |
| af-1011-discovery | dsh | todo | | |
| af-1012-ui-topology | dsh | todo | | |
| af-1013-ui-history | dsh | todo | | |
| af-1014-ui-discovery | dsh | todo | | |
| af-1015-live-mode | dsh | todo | | |
| af-1016-http-client | dsh | todo | | |
| af-1017-http-fixtures | dsh | todo | | |

Decisions made in this phase: `docs/decisions/sqlite-first.md`
Open questions: real adapters (Proxmox x2, OPNsense, TrueNAS, Home Assistant) need read-only API tokens and fixtures recorded from the owner's lab; MCP server needs the MCP SDK approved first.
Battle af-m3-store done: PRs #29, #30, #31
Battle af-m4-views done: PRs #37, #38, #39
Battle af-m5-live done: PRs #45, #46, #47
Real adapters and the MCP server move to campaign `adapters` (`docs/work-items/PHASE-adapters.md`).
