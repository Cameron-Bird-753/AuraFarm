# Adapter HTTP: one client, TLS always on, recorded fixtures

- Status: accepted (owner, approved with battle af-m5-live)
- Date: 2026-12-06

## Context
Milestone 3 adds read-only adapters for Proxmox VE (two instances), OPNsense, TrueNAS and Home Assistant. Each talks HTTP(S) to a lab service, often with a self-signed or private-CA certificate. Agents and CI have no lab access, so adapters must be testable on recorded responses. Two instances of the same adapter need different tokens.

## Decision
- All adapter HTTP goes through `aurafarm_sdk.http` (httpx, already approved): `https://` by default, a per-instance CA bundle for private certificates, never `verify=False` and no config key that turns verification off. Plain `http://` only with an explicit `allow_http: true` per instance.
- Errors map to the contract error codes (`unreachable`, `timeout`, `auth_failed`, `rate_limited`, `degraded`); details never hold URLs with queries, header values or bodies.
- Tests and demo use recorded JSON fixtures replayed by `ReplayTransport`; fixtures are recorded by the owner with `python -m aurafarm_sdk.record` on the PC, redacted at record time, and checked by a guard test in CI.
- Secrets are looked up per instance first (`<adapter>__<instance>__<name>`), then by plain name.
- The hub runs in `demo` (default) or `live` mode; live mode needs an explicit inventory path.

## Consequences
- A real adapter is: manifest + client calls + mapping code + recorded fixtures + contract tests; no new package.
- Owner work per adapter: a read-only API token, a CA bundle if the service uses a private certificate, and one recording run.
- Recorded fixtures can still contain lab names and addresses (not secrets); the owner reviews them before they are committed.
