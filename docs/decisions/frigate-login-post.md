# Frigate adapter: one login POST, then read-only GETs

- Status: accepted (owner; approved with battle af-m8-adapters)
- Date: 2026-12-19

## Context
Adapters are read-only and `docs/decisions/adapter-http.md` gives them a GET-only HTTP helper. Frigate (0.14+) has no API tokens: its authenticated port 8971 accepts a session JWT that `POST /api/login` returns as a cookie for a Frigate user and password. Frigate's unauthenticated port 5000 must not be exposed beyond the Frigate host, so it is not an option for the hub.

## Decision
- The `frigate` adapter may send exactly one non-GET request: `POST /api/login` with the instance's `username` and `password` secrets. It changes nothing in Frigate; it only opens a session. Every other request is a GET through `aurafarm_sdk.http.get_json`.
- The session cookie lives only in the adapter's own HTTP client (never logged, returned or stored). The adapter logs in once, reuses the session and logs in again at most once per call when the session has expired.
- The login sends a password, so the adapter refuses any base URL that is not `https://`, even with `allow_http: true`. Both a private certificate (`ca_bundle`) and a reverse proxy with a public certificate are supported.
- The Frigate user is a dedicated `aurafarm` user with the `viewer` role where the Frigate version has roles.
- Tests prove it: every request in a full run is a GET except `POST /api/login`, and `adapter.py` contains one `.post(` and no other write call.

## Consequences
- A wrong password costs a login attempt per call; Frigate's failed-login rate limit then answers 429, which the hub shows as `rate_limited`.
- Fixtures cannot be recorded with the login POST: the owner records with a browser session cookie, and the hand-written login fixture is copied next to the recording.
- Frigate write actions (camera on/off, PTZ) need a later decision, roles and the audit log.
