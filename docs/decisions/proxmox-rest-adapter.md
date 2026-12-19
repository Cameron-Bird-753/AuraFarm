# Proxmox VE: own read-only REST adapter, no third-party MCP

- Status: accepted (owner, 2026-12-18; approved with battle af-m6-adapters)
- Date: 2026-12-18

## Context
The roadmap allowed proxying community MCP servers for Proxmox, OPNsense and TrueNAS. The owner does not trust third-party Proxmox MCP servers: they ask for broad tokens, expose write tools and add dependencies the hub cannot review. The lab has standalone Proxmox hosts (`pve2` now, `pve1` later), each with its own read-only token; `pve2` is reached through the owner's reverse proxy with a public (Let's Encrypt) certificate.

## Decision
- Proxmox VE is reached only through the hub's own adapter `adapters/proxmox`, calling the Proxmox REST API (`/api2/json/...`) with GET requests through `aurafarm_sdk.http` (TLS always verified). No MCP server sits between the hub and Proxmox.
- Auth is one API token per instance (`PVEAPIToken=USER@REALM!TOKENID=SECRET`), stored as the instance secret `proxmox__<instance>__api_token`; the token's role is `PVEAuditor` (read-only, enforced by Proxmox).
- One adapter, many instances: each host is one `instances.yaml` entry with its own `http` block (a `ca_bundle` only for a host without a public certificate).

## Consequences
- Write actions (start, stop, snapshot) need a later decision, roles and the audit log; the v1 adapter has none and a test proves it sends only GET.
- Upstream API changes are caught by `supported_versions` (`>=8.0`) and the fixtures the owner records.
- Other services may still use an owner-approved upstream MCP; that is decided per server.
