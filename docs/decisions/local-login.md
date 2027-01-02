# Basic login in the hub

Status: accepted (owner, 2026-12-31: basic login now, MFA and OAuth later). Extends `local-writes.md`: its request checks stay for
local use, and roles now decide who may write.

## Decision
- Users, password hashes and sessions live in the hub's SQLite database. Sessions are random tokens in an `HttpOnly`,
  `SameSite=Strict` cookie; only their hash is stored, so they can be ended at once. No JWT.
- Two roles: admin and viewer. Every route is closed unless it is on a short public list.
- Passwords are hashed with the standard library's scrypt, so no package is added.
- The first admin is made on the command line of the hub's machine, not on a web page that the first visitor could claim.
- Signing in over the network works only through one configured https address. Without it, login and writes stay local.

## Consequences
- The hub no longer shows anything but its health and the login state to someone who is not signed in.
- A reverse proxy with TLS is needed for use from another machine.
- Demo mode can run without login, on this machine only.
- SSO (Authentik or Authelia, roadmap) can later sit beside or replace the password step.
