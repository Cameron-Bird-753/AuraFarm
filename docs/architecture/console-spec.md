# AuraFarm Console spec (Sonnet one-branch build, 2026-12-19)

Goal: the roadmap's Phase 2 UI exists as a modern app shell. Every screen is there. Parts the hub cannot serve yet show sample data in demo mode and a visible TODO everywhere. Plus `mocklab`: a local fake Proxmox / Home Assistant / Frigate server, so live mode can run end to end without the real lab.

Checked against main 5b11ad1 (UI pages Services, Topology, Discovery, service detail; hub endpoints `/api/health`, `/api/services`, `/api/services/{id}`, `/api/services/{id}/history`, `/api/topology`, `/api/discovery`; adapters demo, proxmox, homeassistant, frigate with sample fixtures in `adapters/<id>/fixtures/http/sample/`).

## Task order and time
Order: c1, c2, c6, c3, c4, c5 (mocklab before the big pages). If time runs short, c5 ships Settings and Status only and the other c5 pages become one-line pages with their TodoBadge.

## 0. Rules for every task
- No new packages (Python or npm). Plain React 19 + CSS; the existing `getJson` client; no data-fetching, chart, grid-layout or graph library. Charts are small hand-made SVG.
- No write to any service. The hub's case store is the only thing the UI writes, and diagnostic checks go through `POST /api/checks`. Buttons for actions the hub does not have yet are rendered `disabled` with a TODO badge.
- Data from services (names, log lines, detail strings) is untrusted: render as plain text only (no `dangerouslySetInnerHTML`, no links built from it except `ServiceSummary.url` with an `http:`/`https:` scheme check).
- Keep the current behaviour and tests of Services, service detail, Topology and Discovery. Tests may change only where the shell's markup changed (nav, header); say which.
- UI tests: vitest + @testing-library/react (already installed). Python: `python -m pytest -q`, `ruff check .`, `ruff format --check .`. Tests never open a network connection.
- Accessible: every control has a name, focus is visible, the sidebar is a `nav` with `aria-label="Main"`, the current page link has `aria-current="page"`.

## 1. Shell and TODO system (task c1-shell)
- Layout: left sidebar (collapsible to icons at < 900 px width), top bar, main area. Dark theme by default from the existing CSS variables in `ui/src/app/app.css`; add tokens for spacing, radius, card shadow and an accent colour; one `ui/src/app/theme.css`.
- Top bar: product name, hub status (today's text: version and mode), a mode pill `DEMO` (amber) or `LIVE` (green) from `/api/health` `mode`, and a "sample data" pill shown whenever the current page shows any sample data (section 2).
- Sidebar groups and routes (hash routes; extend `useHashRoute`, unknown hashes still go to the default page):
  - Overview: Dashboard `#/` (new default), Services `#/services` (and `#/service/<id>` as today), Topology `#/topology`, Discovery `#/discovery`
  - Troubleshoot: Console `#/console`, Runbooks `#/runbooks`, Logs `#/logs`, Cases `#/cases`
  - Admin: Users and roles `#/users`, Settings `#/settings`
  - Public: Status page `#/status` (renders without the sidebar: the guest view)
- Existing links to `#/` meaning Services must keep working: `#/service/<id>` stays; anything that linked to the Services list now uses `#/services`. Closing a service detail replaces the hash with `#/services` (today `ServicesPage.tsx` clears it to `''`, which would now mean the Dashboard): update `ServicesPage.test.tsx` for it. Update the default-route and unknown-hash tests in `App.test.tsx` to expect the Dashboard.
- `useHubMode` (section 2) replaces App's own `/api/health` fetch in `App.tsx`; there is one health fetch, not two.
- `TodoBadge` component (`ui/src/app/TodoBadge.tsx`): a small outlined badge "TODO" plus a short text; the badge itself adds "needs", e.g. `TODO: needs /api/logs`. Props: `needs: string` (written plainly, e.g. `/api/logs` or `LLM provider and hub MCP`) and `id` (a key from the TODO list). Has `title` with the full text and is announced to screen readers.
- `ui/src/app/todos.ts`: one typed list of every TODO in the UI: `{ id, page, text, needs, roadmap }` (roadmap = the roadmap section it comes from). Every `TodoBadge` uses an id from this list (test: every id used exists, every id is used at least once; there is no `@types/node`, so scan the sources with `import.meta.glob('../**/*.tsx', { query: '?raw', import: 'default', eager: true })`, not `fs`).
- Settings page includes a "Not built yet" table rendered from `todos.ts`.
- `docs/architecture/ui-todo.md`: the same list as a table (id, page, what, needs, roadmap section), with a line that `ui/src/app/todos.ts` is the source.

## 2. Sample data layer (task c2-sample-data)
- `ui/src/sample/` holds typed sample data for features the hub does not serve: log lines, public status tiles and the example chat. Names use the demo inventory (hosts and services in `inventory/demo/`), so they line up with real demo data. Never real hostnames or IPs from the owner's lab.
- Features with a hub endpoint (`docs/architecture/hub-api-spec.md`) call it in both modes and return `source: 'hub'`; the sample rules below apply to the rest.
- `ui/src/data/` is the only place pages get sample or feature data from (plain hub reads such as `/api/services` also use `useApi` and `getJson` directly). A feature without a hub endpoint has one function (`getLogs`, `getStatusTiles`, `getChatExample`) returning `{ source: 'hub' | 'sample' | 'none', data }`.
  - In demo mode they return sample data with `source: 'sample'`.
  - In live mode they return `source: 'none'` and empty data; the page shows an empty state with its TodoBadge. Sample data is never shown in live mode (test this for each function).
  - When a hub endpoint exists later, only the function body changes. The function's doc comment names the endpoint it will call (`/api/logs`, ...); the same names appear in `todos.ts` `needs`.
- A hook `useHubMode()` reads `/api/health` once (every 5 s until the hub answers) and shares the mode (context); while unknown, pages treat it as live (show no sample data).
- Built-in constants are not sample data: the role matrix (section 5) appears in both modes.

## 3. Dashboard (task c3-dashboard)
- Summary row: counts of services up / degraded / down / unknown (real, from `/api/services`), discovery new and missing counts (real, `/api/discovery`), hub mode.
- Service cards grouped by a switch: Host | VLAN | Category (default Host). Host and category from `ServiceSummary`; VLAN from `/api/topology`: `in_vlan` edges go from `host:<id>` to `vlan:<id>`; a service appears under every VLAN its host is in; no VLAN = "No VLAN". Cards reuse `ServiceCard` and open `#/service/<id>`; give `ServiceCard` an optional slot for the pin toggle. Pinned services (stored in `localStorage` key `aurafarm.pins`, ids only; tests clear `localStorage` in `afterEach`) show first in a "Pinned" group.
- Resource panels (from `/api/resources`; WAN keeps a TodoBadge): per Proxmox host CPU and RAM bars plus a 24-point SVG sparkline; storage with capacity bars; the WAN panel is empty until an OPNsense adapter exists.
- Layout: CSS grid, responsive (1 / 2 / 3 columns). No drag-and-drop; a disabled "Edit layout" button with TodoBadge `needs: server-side layouts`.

## 4. Troubleshooting console and runbooks (task c4-console)
- Console page `#/console`, three columns on wide screens (stacked when narrow): Manual checks | Timeline | Chat.
- Manual checks: target dropdown (inventory services), a port choice from the service's listed ports, and buttons DNS lookup, Port, HTTP, TLS that call `POST /api/checks` (`docs/architecture/hub-api-spec.md` section 5) in both modes. Ping and Traceroute stay disabled with a TodoBadge. A button is also disabled when the inventory lacks what the check needs.
- Timeline: newest first; each card shows check, target, result pill, duration, time, detail; actions Re-run, Details (expands), Copy (copies a plain-text line with `navigator.clipboard.writeText`; user-event's `setup()` replaces `navigator.clipboard`, so stub it after setup). Kept in memory only; a Clear button, and "Save as case", which opens a case for the chosen service with that service's checks.
- Chat: the panel layout (message list, input, send) with input and send disabled, an example exchange from sample data shown as "example" in demo mode, and TodoBadge `needs: LLM provider and hub MCP`.
- Runbooks page `#/runbooks`: the hub's guided runbooks in both modes, see `runbooks-spec.md`.

## 5. Logs, cases, users, settings, status page (task c5-pages)
- Logs `#/logs`: table of sample log lines (time, severity, service, host, source, message), filters for service, severity and text, newest first, 200 rows max. TodoBadge `needs /api/logs (roadmap Phase 3)`.
- Cases `#/cases`: list, search, open, create, edit and resolve cases (`/api/cases`, hub-api-spec section 4).
- Users and roles `#/users`: the role matrix from `docs/architecture/roadmap.md` "Users, roles and privileges" (read the section; render roles and what each may do) under the heading "Planned roles", with TodoBadge `needs: a tier on each hub route`. Above it, for admins, the hub's users from `/api/users`: list, add, change role, disable and enable, set a password (`auth-spec.md` section 6). No sample users.
- Settings `#/settings`: hub version, mode, contract (real, `/api/health`); adapter instances from `/api/instances`; the "Not built yet" table (section 1).
- Status page `#/status`: guest view without sidebar: big overall state, tiles for public services (demo: sample list of which services are public, up/down from real `/api/services` health when the service exists; live: empty state, since which services are public is not stored yet), no hostnames, IPs, URLs or camera items. TodoBadge `needs: public tiles setting`.

## 6. mocklab: fake homelab server (task c6-mocklab, third in order)
- New package `mocklab/src/aurafarm_mocklab/` with tests in `mocklab/tests/`; add `mocklab/src` to `pythonpath` and `mocklab/tests` to `testpaths` in the root `pyproject.toml` (config only; no dependency change). Uses only FastAPI, uvicorn and httpx (already pinned).
- `create_app(fixture_dir: Path, *, slow_seconds: float = 3.0) -> FastAPI`: loads every fixture file (format: `docs/architecture/hub-live-spec.md` section 3) in the folder and answers a request whose method, path and query match one with that status and JSON body. Routing: register `/_mocklab/*` first, then one catch-all route that matches on the raw `request.url.path` (HA calls `/api/` with a trailing slash and adapters do not follow redirects, so no redirect may happen). No match: 404 `{"error": "no fixture"}`. `POST /api/login` fixtures (Frigate) also set a cookie `frigate_token=mocklab` so the session path is exercised.
- Faults, per app: `PUT /_mocklab/fault` with `{"mode": "ok" | "slow" | "down" | "error" | "auth"}`: slow = sleep `slow_seconds` before answering (tests pass a tiny value; the mocklab inventory uses `timeout: 2`, so slow shows as a timeout); down = 503 for everything; error = 500; auth = 401. `GET /_mocklab/fault` returns the mode. `/_mocklab/*` never collides with fixture paths.
- CLI `python -m aurafarm_mocklab --serve ADAPTER:INSTANCE:PORT [--serve ...] [--tls-cert PEM --tls-key PEM] [--fault ADAPTER=MODE]`: serves `adapters/<ADAPTER>/fixtures/http/<INSTANCE>/` on `127.0.0.1:<PORT>` (never another interface), all servers in one process (`asyncio.gather` of `uvicorn.Server.serve()`; Ctrl+C stops all; check by hand). There is no `--host` option. With `--tls-cert/--tls-key` every server uses https. Second command `python -m aurafarm_mocklab fault --port PORT MODE [--ca PEM]` sends the PUT with httpx to 127.0.0.1 (https with that CA when `--ca` is given).
- Live inventory `inventory/mocklab/`: `vlans.yaml`, `hosts.yaml`, `services.yaml` and `instances.yaml` are all required (`inventory/loader.py`). Describe the sample lab the fixtures describe; service entities are `<adapter>:sample:<native id>` as used in each adapter's hub/inventory tests. Instance settings sit under `config.http`: proxmox sample `base_url: http://127.0.0.1:8801`, homeassistant sample `http://127.0.0.1:8802` (both `allow_http: true`), frigate sample `https://127.0.0.1:8803` with `ca_bundle: mocklab/.tls/cert.pem` (relative; run the hub from the repo root; Frigate refuses http by design); all `timeout: 2`. The hub refuses to start if the cert file is missing: the README says to make it first.
- `mocklab/README.md`: how to run, including making a local self-signed certificate with OpenSSL (Git for Windows ships it; in Git Bash put `MSYS_NO_PATHCONV=1` in front, or `-subj` is mangled): `openssl req -x509 -newkey rsa:2048 -nodes -keyout mocklab/.tls/key.pem -out mocklab/.tls/cert.pem -days 30 -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"`; add `mocklab/.tls/` to `.gitignore`. Secrets: set `AURAFARM_SECRET_<ADAPTER>__SAMPLE__<NAME>=mocklab` env vars (list the exact names from each manifest); mocklab ignores their values. Then `AURAFARM_MODE=live AURAFARM_INVENTORY=inventory/mocklab AURAFARM_DATA=data/mocklab AURAFARM_POLL_SECONDS=5 python -m aurafarm_hub` (own data folder so demo and mocklab history do not mix; check the poll variable's name in `config.py`), with PowerShell equivalents, and `npm --prefix ui run dev` (verify the env var names against `hub/src/aurafarm_hub/config.py`). Shows how to flip a fault and what the UI should show.
- Tests (FastAPI `TestClient`, no network): every fixture file of every adapter's `sample` folder is served with its status and body; unmatched -> 404; each fault mode; login sets the cookie; CLI parsing (bad `--serve`, port range, unknown fault). A guard test that the CLI builds every server config with host `127.0.0.1` and has no `--host` option.
- Docs: add `mocklab/` to the repo layout table in `docs/architecture/overview.md` and a "Testing live mode without a lab" paragraph.
