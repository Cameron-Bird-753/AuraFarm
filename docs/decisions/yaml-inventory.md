# Inventory: YAML files in Git

- Status: accepted (owner, 2026-12-06)
- Date: 2026-12-06

## Context
Every other part of the hub reads the inventory (hosts, VLANs, services, dependencies). The roadmap named NetBox or a Git repo of YAML files.

## Decision
- The source of truth is a folder of YAML files (`inventory/`), validated by pydantic models in the hub.
- Records carry stable IDs; discovered items use the adapter global ID `adapter:instance:native_id`.
- Addresses are dual-stack (IPv4 and IPv6 fields) from the start.
- `inventory/demo/` describes the fake homelab used by demo mode and tests.
- Discovery later proposes changes to the YAML; it never rewrites it silently.

## Consequences
- No extra service; changes are reviewed as Git diffs.
- A NetBox adapter can feed the same model later.
