# Homelab Command Center Plan

Last updated: 2026-11-14 · Source doc: https://claude.ai/artifact/WEjeg5xA1p8TSYk7QAq1sV

## Overview

Build one hub that maps the whole homelab, talks to every service, and stays usable when the network breaks. It has four parts: an inventory of what exists, a hub that connects to Home Assistant, Proxmox, TrueNAS, OPNsense and Docker, a log service, and a web UI with a dashboard and a troubleshooting console that mixes chat and buttons.

**Design principles**

- **One core, several front doors.** All service connectors live in one backend. MCP serves Claude and the IDE; REST/WebSocket serves the UI. Dashboards and buttons never depend on an LLM.
- **The troubleshooter can't live on what it troubleshoots.** A small rescue agent runs on separate hardware (Pi or mini PC) on the management network, with a static IP and cached last-known state.
- **Read-only first.** Write actions come later, behind roles, confirmations and an audit log.
- **One vocabulary.** Inventory names (service, host, VLAN) are the same labels used in logs, metrics and the UI, so everything links to everything.

## Decisions so far

| Area | Decision | Notes |
| --- | --- | --- |
| Backend, adapters, agents | Python | FastAPI + MCP SDK; adapters are Python packages so community contributors can add Frigate, Nginx, etc. |
| UI | React (recommended over Angular) | Larger dashboard ecosystem: react-grid-layout for user layouts, React Flow for topology; Vite + TanStack Query for speed |
| Chat LLM | Pluggable provider | Cloud APIs (Claude, OpenAI) or local Ollama; fall back to local when the WAN is down |
| Packaging | Docker compose, HA add-on, bare binary/systemd | Compose for the hub; systemd binary for the rescue agent; HA add-on as a slimmer hub build |
| Rescue agent | On a Proxmox host for now | Designed to move to a Pi/mini PC; see Edge cases for what this can't cover |
| Metrics and logs | Hub UI draws its own charts; Grafana optional | Grafana isn't installed, so VictoriaMetrics + VictoriaLogs (single binaries, low RAM) are the lead candidates |

**Current lab facts:** two standalone Proxmox hosts (not clustered), a bare-metal OPNsense router, TrueNAS, Home Assistant. Adapters must support multiple instances of the same service from day one.

## Phase 0: Inventory and map

A single source of truth comes first: NetBox (full IPAM, VLANs, devices, cables) or a Git repo of YAML files if you want something lighter. Every other part reads from it.

| Source | What discovery pulls |
| --- | --- |
| OPNsense API | Interfaces, VLANs, DHCP leases, ARP/NDP, firewall aliases, Unbound overrides |
| Proxmox API | Nodes, VMs, LXCs, storage, bridges |
| TrueNAS API | Pools, datasets, shares, apps |
| Home Assistant API | Devices, entities, integrations |
| Docker / reverse proxy | Containers, hostname to backend routes |
| nmap per VLAN | Anything unmanaged |

**Outputs**

- A generated topology diagram: internet, firewall, VLANs, hosts, VMs/containers, services.
- A service catalog: URL, host, ports, owner, docs link.
- A dependency map (e.g. Jellyfin needs the TrueNAS NFS share, the Docker host and Unbound). Runbooks and root-cause checks walk this map.

## Phase 1: Central hub and MCP gateway

The hub core owns one adapter per service and exposes the same tools to the UI, the chat panel and Claude/IDE.

```mermaid
flowchart LR
    subgraph Clients
        UI["Web UI<br/>REST + WebSocket"]
        CHAT["Chat panel<br/>LLM calling hub tools"]
        IDE["Claude / IDE<br/>MCP, Developer profile"]
    end
    subgraph Hub["Hub core"]
        AUTH["Auth + RBAC<br/>role and tier checked per call"]
        TOOLS["Unified tools<br/>inventory, checks, logs, actions"]
        ADAPT["Adapters<br/>one per service, REST or MCP proxy"]
        DB["State + audit DB<br/>cache, history, cases, audit log"]
    end
    subgraph Services
        HA[Home Assistant]
        PVE["Proxmox VE (x2)"]
        NAS[TrueNAS]
        OPN[OPNsense]
        DOCK[Docker hosts]
        LOGS[Log store]
    end
    RESCUE["Rescue agent, separate hardware<br/>cached state, local checks, break-glass"]
    UI --> AUTH
    CHAT --> AUTH
    IDE --> AUTH
    AUTH --> TOOLS --> ADAPT
    TOOLS --- DB
    ADAPT --> HA & PVE & NAS & OPN & DOCK & LOGS
    RESCUE -. direct probes .-> OPN
    RESCUE -. direct probes .-> PVE
```

Clients never call services directly: the hub checks the user's role, then an adapter makes the call. The rescue agent probes the network on its own when the hub is unreachable.

**Adapters** share one interface: `discover()`, `health()`, `get_state()`, `actions[]` (full contract below). Where a solid upstream MCP server exists (Home Assistant has an official one; community servers exist for Proxmox, OPNsense and TrueNAS), the hub can proxy it. Otherwise it calls the REST API directly, which is usually more reliable and easier to keep least-privilege.

**Unified MCP tools**

- Inventory: `list_services`, `get_service(name)`, `get_topology`
- Checks: `check_health`, `ping`, `dns_lookup`, `port_check`, `http_check`, `tls_check`, `traceroute`
- Data: `get_logs`, `get_metrics`
- Namespaced service tools: `proxmox.list_vms`, `ha.get_entity`, `opnsense.get_leases`

**Stack:** Python (FastAPI + MCP SDK) for the hub and adapters, React for the UI, with SQLite or Postgres for state, history, cases and the audit log.

## Phase 2: UI

The UI has a dashboard for everyday viewing and an admin console for troubleshooting. What each user sees depends on their role (see Users, roles and privileges).

**Dashboard**

- Service cards: status, latency, version, quick link; grouped by VLAN, host or category
- Interactive topology map, coloured by health; click a node for details and dependencies
- Resource panels: Proxmox CPU/RAM, TrueNAS pool health and capacity, OPNsense WAN status and throughput

**Admin troubleshooting console (chat + buttons)**

- **Chat panel:** ask "Why can't I reach Home Assistant?". The assistant runs tools and replies with result cards plus suggested next actions as buttons: *Check DNS*, *Test reverse proxy*, *View HA logs*.
- **Timeline:** every check, from chat or a button, lands as a card with re-run, details and copy.
- **Manual mode:** a fixed panel of diagnostic buttons and target dropdowns that works with no LLM.
- **Guided runbooks:** step-by-step trees that walk the dependency chain. For "can't reach service X": client → gateway → DNS → firewall → reverse proxy → host → container/VM → app → storage. Each step is a pass/fail button.
- **Degraded mode:** when the core network is down, the rescue agent serves a minimal page by IP with cached topology and local checks (gateway reachable, WAN up, which hosts answer ARP).

**Views**

| View | Who | Landing | What they can do | Chat |
| --- | --- | --- | --- | --- |
| Guest | Anyone on the LAN, no login (can be turned off) | Status page | See tiles the Owner marked public: "internet up", Wi-Fi guest QR, service up/down. No hostnames, IPs or camera feeds | Optional, answers only from public status ("is Plex down?") |
| Standard | Logged-in users (Household and up) | Their own dashboard | Customize layout, pick widgets, pin services, favourites; basic checks; operate own HA devices | Yes: questions and basic checks within their scope |
| Admin | Owner, Operator | Standard view + Admin area | Troubleshooting console, logs, cases, runbooks, changes, backups, users | Yes: full tool access under their role, with action buttons |

- **Layouts:** a default layout set by the Owner; each user can copy and edit it. Layouts are stored server-side so they follow the user across devices. Admin can reset or lock a layout (e.g. a wall-tablet kiosk).
- **Widgets come from adapters.** Each adapter declares the widgets it offers (camera grid for Frigate, cert expiry for Nginx), so new integrations show up in the widget picker automatically.
- **Chat is one component with role-based scope.** The same chat widget appears in the standard and admin views; the role decides which tools it can call.

## Phase 3: Log intelligence and monitoring

A log service collects logs from every source, tags them with inventory labels, and feeds alerts, dashboards, runbooks and chat. Pipeline: sources → Vector or Grafana Alloy (disk-buffered) → Loki or VictoriaLogs (stored on TrueNAS) → hub log adapter.

| Source | How to ship | Worth capturing |
| --- | --- | --- |
| OPNsense | Remote syslog target | Firewall filterlog, Unbound DNS, DHCP, gateway/WAN events, IDS |
| Proxmox | Agent reading journald + task history via API | pveproxy, pvedaemon, corosync, backups, storage errors |
| Home Assistant | Supervisor logs API, journald, or log file | Integration errors, unavailable entities, automation failures |
| TrueNAS | Built-in remote syslog | Pool/disk errors, SMART, scrubs, replication, apps |
| Docker hosts | Agent on Docker socket | stdout/stderr, restarts, OOM kills |
| Reverse proxy | Access logs | 4xx/5xx per host, upstream timeouts |

**Analysis in the hub**

- **Normalization:** every line gets `service`, `host`, `vm_id`, `vlan`, `source`, `severity`; OPNsense and proxy logs parsed into fields.
- **Alert rules:** error-rate spikes, WAN flaps, SMART errors, failed backups, HA integrations unavailable, repeated firewall blocks.
- **Pattern clustering** (e.g. Drain3): similar lines grouped into signatures with counts, which also keeps LLM input small.
- **New-error detection:** flags signatures never seen before.
- **Change timeline:** log events merged with Proxmox tasks, HA restarts, config and container updates.

**MCP tools:** `logs.query`, `logs.top_errors`, `logs.new_signatures`, `logs.around(timestamp)`, `logs.firewall_blocks`, `timeline.changes`.

**In troubleshooting:** each runbook step pulls its own logs (DNS step shows Unbound lines, proxy step shows 502s, firewall step shows blocks). "Explain this" buttons send clustered signatures to the LLM. An incident view gathers checks, logs, metrics and changes for a time window.

**Metrics and uptime:** Uptime Kuma or Gatus for simple uptime; VictoriaMetrics or Prometheus + exporters for metrics, charted in the hub UI (Grafana optional). Alerts go out through ntfy, Gotify or HA, each linking to its runbook.

**Resilience:** collectors buffer when the store is down; the rescue agent keeps a local copy of recent gateway, DHCP and DNS logs.

## Phase 4: Development integration

The same MCP server plugs into Claude Code or your IDE, so feature work on HA automations, OPNsense rules, Proxmox templates or TrueNAS apps uses real entity IDs, configs and paths instead of guesses.

- **Dev profile:** a separate MCP token with the Developer role: read state, read logs, run dry-runs; no production writes.
- **Config as code:** HA YAML, compose files, OPNsense config backups and Terraform/Ansible for Proxmox live in Git. The hub diffs live state against Git to flag drift.
- **Safe loop:** dry-run and validate tools (HA config check, `ansible --check`), a staging VM/LXC, and `logs.query` to see whether a change caused new errors.

## Adapter contract

Every integration (Home Assistant, Proxmox, Frigate, Nginx, anything later) is a Python package that ships a manifest and implements one interface. The hub never special-cases a technology; the UI, MCP tools, runbooks, logs and backups all work through this contract.

**Manifest** (declares what the adapter is and needs, checked before install):

```yaml
id: frigate
name: Frigate NVR
version: 0.3.0
contract: 1            # contract version the hub checks
category: [nvr, cameras]
multi_instance: true
config_schema: config.schema.json   # drives the add-integration form
auth: [api_key, none]
secrets: [api_key]     # resolved through the secret provider
network: ["http(s) to the configured host only"]
capabilities: [discover, health, state, metrics, logs, actions, checks, widgets]
actions:
  - id: restart_camera
    tier: operate
    destructive: false
    supports_dry_run: false
widgets: [camera_grid, detector_stats]
log_sources: [{type: docker, container: frigate}]
backup: {supported: true, method: config_export}
supported_versions: ">=0.14"
```

**Interface** (every method optional except `health`):

```python
class Adapter(Protocol):
    async def health(self) -> Health: ...             # up/degraded/down + reason code
    async def discover(self) -> list[Entity]: ...     # hosts, services, devices, with stable IDs
    async def state(self, entity_id: str) -> State: ...
    async def metrics(self) -> list[Metric]: ...
    async def actions(self) -> list[ActionSpec]: ...
    async def run(self, action: str, args: dict, dry_run: bool) -> ActionResult: ...
    async def checks(self) -> list[Check]: ...        # steps runbooks can use
    async def backup(self, target: BackupTarget) -> BackupResult: ...
    async def restore(self, ref: BackupRef, dry_run: bool) -> ActionResult: ...
```

**Rules every adapter follows**

- **Stable global IDs:** `adapter:instance:native_id` (e.g. `proxmox:pve2:vm/105`), so two Proxmox hosts with the same VMID never collide.
- **Standard error codes:** `unreachable`, `auth_failed`, `timeout`, `rate_limited`, `unsupported_version`, `degraded`. Runbooks and chat reason over these, not raw exceptions.
- **Timeouts and backoff** set by the hub, not the adapter; results cached with a max age so a slow service can't stall the dashboard.
- **Events over polling** where the service offers them (HA WebSocket, MQTT from Frigate); polling otherwise.
- **Redaction hook:** adapters mark sensitive fields so they never reach logs, the UI or the LLM.
- **Tests:** each adapter ships recorded API fixtures; the hub's contract test suite runs against them in CI, and the same fixtures power demo mode.

**Distribution:** adapters install as Python entry points (`pip install homelab-adapter-frigate`) or drop-in folders. A cookiecutter template generates a new adapter with manifest, schema, fixtures and tests. Third-party adapters run with only the secrets and network targets their manifest declares; signing and sandboxing are on the research list.

## Secrets and vaults

The hub reads secrets through a **secret provider interface**, so users pick their backend and adapters only ever ask for a secret by name. Default for a fresh install: an encrypted local file; recommended upgrade: Infisical or OpenBao.

| Option | Self-hosted | How the hub reads it | Fit |
| --- | --- | --- | --- |
| Encrypted file (SOPS + age) | No service needed | Hub decrypts at start with an age key | Default; simplest; secrets live in Git safely |
| systemd credentials / Docker secrets | Built into the OS / Docker | Mounted files | Good for the rescue agent and compose installs |
| [Infisical](https://infisical.com/compare/infisical-vs-openbao) | Yes, Docker (Postgres + Redis); MIT core | REST API / Python SDK, machine identity token | Best UI and rotation for a homelab |
| [OpenBao](https://www.ssdnodes.com/learn/self-hosted-secrets-manager) | Yes; open-source Vault fork (MPL 2.0) | Vault-compatible HTTP API (`hvac`), AppRole auth | Most powerful (dynamic secrets, PKI); more to operate |
| HashiCorp Vault | Yes, but no longer open-source licensed | Same API as OpenBao | Supported via the same provider; not the default |
| Vaultwarden | Yes | Bitwarden CLI (`bw`) only; Vaultwarden does not implement Bitwarden Secrets Manager | For people, not machines; optional read-only provider |

**Rules**

- **Bootstrap secret:** the one credential that unlocks the vault (age key, AppRole secret, machine token) is a file or systemd credential, never in the DB.
- **Vault down:** the hub keeps an encrypted in-memory cache with a TTL; the rescue agent has its own minimal encrypted set (router, Proxmox read tokens) so it works when the vault is the thing that's broken.
- **Scoped reads:** an adapter can only read the secrets named in its manifest.
- **Never to the LLM:** secrets are replaced with placeholders before any text goes to chat.

## Case history

Every troubleshooting session becomes a **case** that is saved, searchable and reused, so the second time something breaks is faster than the first.

**What a case stores:** title, affected services (from inventory), symptoms, timeline of checks run (chat and buttons), log signatures and metrics snapshot at the time, root cause, resolution steps, who fixed it, time to resolve, and links to related cases and changes.

**How it gets reused**

- **Similar-case suggestions:** when a new problem starts, the hub matches its log signatures, failed checks and affected services against past cases and shows "this looked like case #12, fixed by remounting the NFS share".
- **Chat memory:** the assistant searches past cases before suggesting fixes and cites them.
- **Promote to runbook:** a resolution that worked can be turned into a runbook step or a one-click fix (behind the right tier).
- **Auto-open cases:** an alert that persists past a threshold opens a draft case with the evidence already attached.
- **Postmortem template** for bigger incidents; export to Markdown.

**Storage:** Postgres (or SQLite for small installs) with full-text search first; vector search (pgvector or sqlite-vec) is on the research list. Cases can be exported, and shared redacted, which lets the community build a shared library of known fixes.

## Change safety: backups and testing

No Operate or Configure action runs without a way back. Backups come first (cheap, covers everything); a test environment comes later for risky changes.

**Change workflow**

1. **Plan:** the action shows what will change (diff or dry-run output).
2. **Protect:** the hub takes a pre-change restore point through the target's adapter.
3. **Apply:** the change runs, logged to the audit log and the open case.
4. **Verify:** health checks and log signatures are compared with before the change.
5. **Keep or roll back:** if checks fail, one click restores the restore point; otherwise the change is recorded as good.

**Restore points per technology**

| Target | Pre-change protection |
| --- | --- |
| Proxmox VM/LXC | Snapshot (fast) or vzdump/Proxmox Backup Server backup |
| OPNsense | Config backup via API (config.xml), restorable through the API or console |
| Home Assistant | HA backup, or Git commit of YAML config |
| TrueNAS | ZFS snapshot of the affected dataset |
| Docker apps | Compose file in Git + volume snapshot |
| The hub itself | DB dump + config before every upgrade |

**Backup providers (pluggable, same idea as adapters)**

- Each provider implements `backup`, `list`, `restore`, `verify`: Proxmox Backup Server, vzdump to NFS, restic, Borg, Kopia, rclone.
- **Targets:** local disk, TrueNAS share, USB, S3-compatible (Backblaze B2, Wasabi, MinIO), another site.
- **Custom methods:** a provider can be a script with a small manifest (inputs, outputs, exit codes), so users can plug in their own.
- **Backup dashboard:** last success per target, size, age, 3-2-1 check, and alerts when a backup is missed.
- **Restore tests:** scheduled test restores (e.g. a VM restored to an isolated network, booted, health-checked, deleted), because an untested backup is a guess.

**Test environment (later phase)**

- Clone a VM/LXC from its latest backup onto the second Proxmox host on an isolated VLAN, apply the change there, run checks, then promote to production.
- HA and OPNsense configs can be validated in containers or VMs before applying.
- The Developer role works here by default.

## Users, roles and privileges

Access is role-based. Users sign in through SSO (Authentik or Authelia), their SSO group maps to one role, and the hub checks the role on every UI action and every MCP tool call.

**Permission tiers.** Every tool and button is tagged with one tier, and each role is granted a set of tiers:

1. **View:** dashboards, service status, topology
2. **Diagnose:** ping, DNS, port/HTTP/TLS checks, runbooks, read logs
3. **Operate:** restart a container/VM, toggle an HA entity, re-run a backup
4. **Configure:** change firewall rules, HA config, VM settings, deploy
5. **Admin:** manage users, roles, API tokens, secrets, audit log

**Roles**

| Role | Who | View | Diagnose | Operate | Configure | Admin |
| --- | --- | --- | --- | --- | --- | --- |
| Owner | You | All | All | All, with confirmation | All, with confirmation | Yes |
| Operator | Trusted co-admin | All | All | All, with confirmation | No | No |
| Developer | You or Claude/IDE in dev sessions | All | All | Staging only | Dry-run only | No |
| Household | Family members | Their dashboards and HA areas | Basic checks ("is the internet down?") | Own HA devices only | No | No |
| Guest / Kiosk | Wall tablet, visitors | Status page only | No | No | No | No |
| AI agent | Chat assistant and automations | Same as the signed-in user | Same as the signed-in user | Same as the signed-in user, never above | No | No |

**Rules**

- **Scopes as well as tiers.** A grant can be limited to services, hosts or HA areas (e.g. Household can operate the living room lights but not the server rack).
- **The AI never escalates.** The chat assistant acts with the signed-in user's role. A Household user asking chat to restart Proxmox gets a refusal, not a workaround.
- **Sensitive data is filtered by role.** Firewall logs, client IPs and DHCP hostnames are visible from Operator up; secrets never show in the UI or reach the LLM.
- **Confirm destructive actions.** Operate and Configure actions show what will change and need a click to confirm; reboots and firewall changes need a typed confirmation.
- **Time-limited elevation.** An Owner can grant Operator rights to someone for a set window (e.g. 2 hours) instead of a permanent upgrade.
- **Separate service accounts.** Each adapter, the dev MCP profile and the chat agent get their own token, so each can be revoked alone.
- **Break-glass account.** A local Owner login on the rescue agent works when SSO is down; it is stored offline and every use is alerted.
- **Audit everything above View:** who, what, when, which role, from chat or button, and the result.

## Security

- Least-privilege API tokens per adapter; most read-only.
- Secrets through the secret provider (SOPS, Infisical or OpenBao; see Secrets and vaults), never in config files or LLM context.
- UI and MCP endpoints LAN/VPN-only, behind SSO; nothing exposed to the internet.
- Treat data returned by services (log lines, entity names) as untrusted input to the LLM.
- Hub and rescue agent on the management VLAN, with firewall rules allowing only the API ports they need.

## Security screening

The hub runs scheduled, scoped security checks on your own network and turns the results into tracked findings. It wraps well-maintained scanners where they exist and implements only the glue: scope, scheduling, diffing against inventory, and findings.

**What it checks, phased**

| Phase | Check | How |
| --- | --- | --- |
| Basic | Open ports per host and VLAN, diffed against what inventory says should be open | nmap or RustScan; alert on new ports |
| Basic | WAN exposure: what the internet can see | Scan from an external vantage (small VPS or a friend's network) and look up your public IP on Shodan/Censys |
| Basic | Firewall audit | OPNsense API: any-to-any rules, WAN port forwards, UPnP/NAT-PMP enabled, unused rules |
| Basic | TLS and certificates | testssl.sh or sslyze: expiry, weak protocols, self-signed on public endpoints |
| Basic | Known CVEs for running versions | Versions from adapters matched against OSV/NVD; Trivy or Grype for container images |
| Intermediate | VLAN segmentation tests | Small probes on each VLAN check e.g. that IoT cannot reach management |
| Intermediate | Web app checks | Nuclei templates: exposed admin panels, default pages, misconfigurations, security headers |
| Intermediate | Host hardening | Lynis on Linux hosts; docker-bench-security on Docker hosts; SSH config audit |
| Intermediate | Intrusion signals | Suricata (on OPNsense) and CrowdSec alerts pulled into logs and cases |
| Advanced | Full vulnerability scanning | Greenbone/OpenVAS (heavy, optional) |
| Advanced | Host intrusion detection / SIEM | Wazuh (heavy, optional) |

**How it works**

- **Scanner plugins** follow the same pattern as adapters: a manifest (tool, scope, schedule, tier) and a parser that turns output into a common **finding**: target, check, severity, evidence, suggested fix, first seen, status.
- **Findings workflow:** new, accepted risk (with reason and expiry), fixed, re-tested. A finding can open a case; a fix can go through Change safety.
- **Scope allowlist:** scans only target networks and hosts in inventory; nothing outside your ranges, ever. Rate limits and quiet hours so scans don't disturb cameras or HA.
- **Permissions:** viewing findings is Operator and up; starting a scan is an Operate-tier action; external-vantage scans need Owner.
- **Security score** on the admin dashboard: open findings by severity, new exposures this week, cert expiries, out-of-date services.
- **Chat:** "what's exposed to the internet?" or "is the IoT VLAN isolated?" runs the matching checks and answers with findings.

## Edge cases

The biggest risk is the hub depending on the things it diagnoses. Each case below names the failure and the design answer.

| Edge case | What goes wrong | Design answer |
| --- | --- | --- |
| Bare-metal router down | Every VLAN loses routing; hub and rescue agent can't reach each other | Laptop direct-connect mode: rescue agent has a static IP on the management VLAN, plus a printed/offline runbook for console access to OPNsense |
| Rescue agent on Proxmox (for now) | If that host dies, the agent dies with it | Put it on the other Proxmox host from the hub; move to a Pi when possible; health-check each other |
| SSO, DNS or vault down | Nobody can log in; hostnames don't resolve; adapters lose credentials | Break-glass login; adapters use IPs from inventory as DNS fallback; cached secrets with TTL |
| Hub's own DB or disk full | Hub stops or loses history | Disk alerts, log retention caps, DB on separate volume, hub self-health on the status page |
| Two standalone Proxmox hosts | Duplicate VMIDs, separate tokens, a VM migrated between hosts looks like a new one | Global IDs per instance; match migrated VMs by MAC/name and keep history |
| DHCP changes an IP | Inventory and checks point at the wrong host | Track devices by MAC; reconcile with OPNsense leases; suggest static leases for servers |
| Alert storm | Router or NAS down makes every service alert | Dependency-aware alerting: alert the root cause, suppress dependents |
| "Works for me" | Hub sees a service as up; clients on another VLAN can't reach it | Checks from several vantage points: hub, rescue agent, and the user's browser (client-side check in the UI) |
| Self-signed certs | Adapters fail TLS or users disable verification | Per-instance CA bundle or certificate pinning; never a global "ignore TLS" |
| Service upgrades break APIs | HA, OPNsense or Proxmox upgrade changes an endpoint | Version detection, `supported_versions` in manifests, `unsupported_version` error, contract tests in CI |
| Polling load | Frequent polling slows OPNsense or HA | Caching, backoff, events/WebSockets, per-adapter rate limits |
| Clock skew | Logs from different hosts don't line up | NTP check as a standard health check; store UTC |
| Secrets in logs | Tokens or passwords end up in log store or chat | Redaction at the collector and again before the LLM |
| Prompt injection | A log line or entity name tells the chat to do something | Tool calls only through typed tools, role checks and confirmation; service data marked untrusted |
| Concurrent actions | Two admins restart the same VM | Per-entity locks; show who is doing what |
| Long-running jobs | Backups or restores time out in the UI | Job queue with progress, cancel and notifications |
| Guest view leaks | Hostnames, IPs or camera feeds shown to guests | Guest tiles are opt-in and use display names only; no cameras in guest view |
| Power outage | Everything goes down at once; boot order matters | UPS (NUT) adapter, shutdown/boot order, post-power-loss checklist |
| Remote access | Admin is away from home | VPN only (WireGuard/Tailscale); never expose the hub publicly |
| Third-party adapters | Community code runs with your credentials | Manifest-scoped secrets and network targets; signing and sandboxing (research) |
| Hub upgrades | DB migration fails mid-upgrade | Automatic backup before upgrade; versioned migrations with rollback |
| IPv6 | Checks and inventory only handle IPv4 | Dual-stack in the data model from the start |

## Open source and documentation

Build it as an open-source project from the first commit: public repo layout, docs and CI from day one, even while the repo is private.

**Project setup**

- **License:** decide early; AGPL-3.0 keeps hosted forks open, Apache-2.0 or MIT maximise adoption (open question).
- **Repo layout:** `hub/` (core + API + MCP), `ui/` (React), `agent/` (rescue agent), `adapters/` (official adapters), `sdk/` (adapter SDK + cookiecutter), `docs/`.
- **Demo mode:** the whole UI runs on recorded fixtures with a fake homelab, for screenshots, contributors and testing without a lab.
- **No telemetry by default.** Opt-in only, if ever.
- **Release process:** semantic versioning, changelog, signed images, published API and adapter-contract versions.
- **Community files:** CONTRIBUTING, CODE_OF_CONDUCT, SECURITY (private vulnerability reporting), issue templates for "new adapter" and "bug".

**Documentation set**

| Doc | Audience | Generated or written |
| --- | --- | --- |
| Quick start (compose, HA add-on, agent) | New users | Written |
| User guide: views, layouts, chat | Household, standard users | Written |
| Admin guide: roles, secrets, backups, troubleshooting | Admins | Written |
| Adapter developer guide + contract reference | Contributors | Written + generated from the SDK |
| REST API reference | Integrators | Generated (OpenAPI from FastAPI) |
| MCP tool reference | Claude/IDE users | Generated from tool definitions |
| Runbook library | Admins | Written; grows from promoted cases |
| Architecture decision records (ADRs) | Maintainers | Written, one per major decision |

Docs site: MkDocs Material, built in CI from `docs/` and versioned per release.

## Research backlog

Ideas to research before they get scheduled; each becomes a phase or an ADR once decided.

| Topic | Why it matters | What to research |
| --- | --- | --- |
| More adapters | Frigate, Nginx/NPM/Traefik, Pi-hole/AdGuard, UniFi/Omada, Authentik, Jellyfin/*arr, Uptime Kuma | API maturity, auth, events vs polling, which have upstream MCP servers |
| UPS (NUT) | Power loss is a common whole-lab failure | NUT API, shutdown/boot ordering across two Proxmox hosts |
| Switches and Wi-Fi | Layer 2 problems are invisible today | SNMP/LLDP for topology, port status, PoE budgets |
| Update tracking | Out-of-date services drive CVEs | Diun/Renovate-style version checks, release notes in the change timeline |
| Network flows | "Who is using bandwidth" questions | NetFlow/IPFIX from OPNsense, ntopng |
| Event bus | Fewer polls, real-time UI | MQTT vs Redis streams vs NATS for hub events |
| Case search | Better similar-case matching | Full-text vs embeddings (pgvector, sqlite-vec), local embedding models |
| MCP auth | Exposing the MCP server safely to IDEs | MCP OAuth support, per-token scopes mapped to roles |
| Local LLM sizing | Chat that works offline | Ollama models that handle tool calling well on your hardware |
| Plugin security | Community adapters run with your secrets | Signing (Sigstore), sandboxing (subprocess, containers, WASM) |
| Wake-on-LAN and power control | Bring hosts back remotely | WoL via OPNsense, IPMI/AMT/smart plugs |
| Mobile and push | Alerts and status on the phone | PWA + web push, ntfy, HA companion app |
| HA add-on build | One of the chosen packaging targets | Add-on constraints, ingress, access to the HA API from the add-on |
| Licence choice | Must be set before the first public release | AGPL vs Apache vs MIT for this kind of project |

## Milestones

1. **Foundations:** repo layout, CI, demo mode, adapter contract v1, secret provider with SOPS default.
2. **Inventory:** NetBox/YAML filled in from discovery; topology diagram generated.
3. **Hub MVP:** read-only adapters for HA, both Proxmox hosts, TrueNAS, OPNsense; MCP server usable from Claude.
4. **Auth, roles and views:** SSO, role mapping, tier tags; guest, standard (customizable) and admin views.
5. **Troubleshooting:** manual buttons, 3 to 5 runbooks, rescue agent on the second Proxmox host, case history v1.
6. **Logs and monitoring:** collectors, normalized labels, alert rules, `logs.*` tools, clustering, change timeline.
7. **Chat:** pluggable LLM in standard and admin views, scoped by role, citing past cases.
8. **Backups and change safety:** restore points per technology, backup providers, backup dashboard.
9. **Security screening, basic:** port diff, WAN exposure, firewall audit, TLS, CVE matching.
10. **Write actions and dev workflow:** Operate/Configure tiers with the change workflow; config in Git, drift detection, Developer MCP profile.
11. **Expansion:** test environment, intermediate security checks, Frigate/Nginx and other adapters, restore tests.
12. **Public release:** licence, docs site, compose + HA add-on + agent packages, contribution guide.

## Open questions

- [ ] Licence: AGPL-3.0, Apache-2.0 or MIT?
- [ ] React confirmed for the UI, or still weighing Angular?
- [ ] Who besides you needs access, and which roles?
- [ ] When can the rescue agent move to dedicated hardware?
- [ ] Is an external vantage point (small VPS) acceptable for WAN exposure scans?
- [ ] Default database: Postgres in compose, or SQLite for a lighter first install?
