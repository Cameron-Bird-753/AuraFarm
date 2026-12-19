# Phase: adapters

Owner: developer. Agents: read only.

Status: done
Kind: feature
Name: The Northern Reach
Plain: read-only adapters for the real lab: Proxmox VE, Home Assistant, Frigate

Goal: The hub reads the owner's real lab in live mode through read-only adapters, each tested in CI on fixtures (hand-written first, later recorded by the owner with the af-1017 recorder): Proxmox VE over its REST API (instance `pve2`, more hosts by config), Home Assistant over its REST API, and Frigate. Roadmap milestone 3 (`docs/architecture/roadmap.md`, "Milestones"); decisions `docs/decisions/adapter-http.md`, `docs/decisions/proxmox-rest-adapter.md`. Battle A spec: `docs/architecture/adapter-proxmox-spec.md`.

Battles:
- A `af-m6-adapters`: Proxmox VE adapter over the read-only REST API (health, nodes, guests, storage, metrics; instance pve2, more instances by config). Status: won.
- B `af-m7-adapters`: Home Assistant adapter over the read-only REST API. Status: won.
- C `af-m8-adapters`: Frigate adapter, read-only. Status: won.

Battle af-m6-adapters done: PRs #50
Battle af-m7-adapters done: PRs #50
Battle af-m8-adapters done: PRs #50

| Task (envelope ID or slug) | Agent | State | SHA / PR | Notes for the next session |
|---|---|---|---|---|
| af-1018-proxmox-health | dsh | todo | | battle af-m6-adapters |
| af-1019-proxmox-inventory | dsh | todo | | battle af-m6-adapters |
| af-1020-proxmox-metrics | dsh | todo | | battle af-m6-adapters |
| af-1021-proxmox-docs | dsh | todo | | battle af-m6-adapters |

Decisions made in this phase: `docs/decisions/proxmox-rest-adapter.md` (owner, 2026-12-18: Proxmox through the hub's own REST adapter only, no third-party MCP).
Open questions: owner recording of real `pve2` fixtures (replaces nothing; joins the sample fixtures); `pve1` later (optional); Home Assistant MCP-proxy path needs the MCP SDK approved first.
