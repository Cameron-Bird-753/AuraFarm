# Overview

AuraFarm is a homelab command center: one hub that knows what exists in the lab (inventory), talks to every service through adapters (Proxmox, OPNsense, TrueNAS, Home Assistant, Docker), and serves a web UI and, later, an MCP server. The full product plan and milestone list is `docs/architecture/roadmap.md`; this page describes what is built and where it lives.

## Principles
- One core, several front doors: all service connectors live in the hub; the UI (REST) and later MCP use the same tools. Dashboards never depend on an LLM.
- Read-only first: no write actions on services until roles, confirmations and the audit log exist. The hub's own case store is the one thing that is written.
- One vocabulary: inventory names are the labels used everywhere else.
- Demo mode: everything runs on recorded fixtures of a fake homelab, so tests, CI and agents never need a real lab or network.
- Data from services (names, log lines) is untrusted input.

## Shape (repo layout)
| Path | What |
|---|---|
| `hub/src/aurafarm_hub/` | FastAPI app: config, API routes, adapter registry, inventory loader, secret providers, SQLite store (`store/`, migrations), login (`auth/`), log feed (`logs/`: syslog receiver, cleaning, the hub's own events), guided setup (`setup/`), the built UI (`ui.py`) and health poller |
| `hub/tests/` | pytest tests for the hub |
| `sdk/src/aurafarm_sdk/` | Adapter contract v1: models, `Adapter` protocol, manifest schema, global IDs, error codes |
| `sdk/tests/` | Contract tests, run against every adapter's fixtures |
| `adapters/<id>/` | One adapter per service: `manifest.yaml`, code, `fixtures/`. Adapters: `demo`, `proxmox` (Proxmox VE, read-only REST), `homeassistant` (read-only HA REST), `frigate` (Frigate NVR, read-only, login session) |
| `runbooks/` | Guided runbooks, one YAML file each: text and the names of existing checks, never commands (`runbooks-spec.md`) |
| `inventory/` | YAML inventory (hosts, VLANs, services, dependencies); `inventory/demo/` is the fake homelab |
| `mocklab/` | `mocklab/src/aurafarm_mocklab/`: a local fake Proxmox / Home Assistant / Frigate server built from the adapters' recorded fixtures (read-only, 127.0.0.1 only); `inventory/mocklab/` is the live inventory that points at it |
| `ui/` | React 19 + TypeScript + Vite web UI |
| `start-aurafarm.ps1` | Installs, sets up and starts everything on Windows (`first-run-spec.md`) |
| `agent/` | Rescue agent (later) |
| `docs/` | architecture, decisions, work items |

Python code is not installed as a package: pytest finds it through `pythonpath` in the root `pyproject.toml`. Pinned Python dependencies are in the root `requirements.txt`; UI dependencies in `ui/package-lock.json`.

## Hub API
Reads: health, services and their history, topology, discovery (`hub-foundation-spec.md`, `hub-store-spec.md`), adapter instances and host and storage use (`hub-api-spec.md`), backups and recent changes (`backups-spec.md`). Writes: troubleshooting cases (stored in SQLite) and diagnostic checks against inventory targets (`hub/src/aurafarm_hub/checks.py`), alone or in the order of a guided runbook (`runbooks/`, `runbooks-spec.md`). Nothing writes to a service.

Logs (`logs-spec.md`): the hub's own events, and syslog from the inventory's hosts when `AURAFARM_SYSLOG` is set. Two threads with fixed rates read and write them, through database connections of their own, so a flood does not slow the API. `/api/logs` is for admins only.

Login (`auth-spec.md`): name and password, sessions in an `HttpOnly` cookie, two roles (viewer reads, admin also writes and manages users). One guard (`api/guard.py`) closes every route except health, the public status and the login routes. Writes are accepted from this machine, or through the one https address in `AURAFARM_PUBLIC_ORIGIN` (`docs/decisions/local-writes.md`, `docs/decisions/local-login.md`). `python -m aurafarm_hub user` makes the first admin and resets passwords.

## UI
Pages: Dashboard, Services, Topology, Discovery, Backups, Changes, Console, Runbooks, Logs, Cases, Users and roles, and Settings read the hub. The chat is still sample data (demo mode) or empty (live mode). The status page shows what an admin chose in `status.yaml`, also without login. Open pages update themselves and mark old data (`ui-foundation-spec.md` section 4). Spec: `console-spec.md`; what is not built: `ui-todo.md`.

Login (`ui/src/auth/`, spec `auth-spec.md` section 6): a session provider reads `GET /api/auth/session` once and holds the answer in memory; signed out, every page but the status page is the login page. `ui/src/api/client.ts` is the one place that sees a 401 and ends the session. A viewer has no Users and no Logs page and disabled write controls (`ui/src/auth/limits.tsx`); the hub is what refuses. Tests get their session from `ui/src/test/session.ts`.

## Running and testing
- Your own lab: `start-aurafarm.ps1`, or `python -m aurafarm_hub setup` and then `start` (`first-run-spec.md`). The settings are in `aurafarm.yaml` in the person's private folder; environment variables win. The hub serves `ui/dist` itself.
- Hub by hand: `python -m aurafarm_hub` (binds 127.0.0.1 by default), demo mode by default; live mode needs `AURAFARM_MODE=live` and `AURAFARM_INVENTORY`. `AURAFARM_AUTH=off` runs demo mode without login.
- Tests: `python -m pytest -q` and `ruff check .`, `ruff format --check .` from the repo root; UI: `cd ui && npm test`. CI job `test` runs all of them.

## Testing live mode without a lab
`mocklab/` serves the recorded fixtures of `adapters/<id>/fixtures/http/sample/` on 127.0.0.1, so the hub can run in live mode (`AURAFARM_MODE=live AURAFARM_INVENTORY=inventory/mocklab`) against fake Proxmox, Home Assistant and Frigate servers. A fault command (slow, down, error, auth) makes a server misbehave so the UI's degraded states can be seen. Steps, certificate and secret names: `mocklab/README.md`. Tests never start it: they use FastAPI's `TestClient`.

## Decisions
`docs/decisions/stack.md`, `docs/decisions/sqlite-first.md`, `docs/decisions/yaml-inventory.md`, `docs/decisions/adapter-http.md`, `docs/decisions/proxmox-rest-adapter.md`, `docs/decisions/frigate-login-post.md`, `docs/decisions/local-writes.md`, `docs/decisions/local-login.md`, `docs/decisions/logs-in-sqlite.md` (proposed).

## Phases
`docs/work-items/PHASE-foundation.md` (done), `docs/work-items/PHASE-hub-mvp.md` (done), `docs/work-items/PHASE-adapters.md` (done; spec `docs/architecture/adapter-proxmox-spec.md`). `docs/work-items/PHASE-login.md` (active; spec `docs/architecture/auth-spec.md`). The console work is specified in `console-spec.md` and `hub-api-spec.md`.
