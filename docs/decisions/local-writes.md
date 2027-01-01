# Writes are local only until the hub has a login

Status: accepted; extended by `local-login.md`: the hub now has a login, these checks stay for local use, and roles decide who may write.

## Why
The hub has no login, and `POST /api/cases` and `POST /api/checks` are its first routes that change or do something. Anyone who can reach the hub, or any web page open in the owner's browser, must not be able to use them.

## Decision
One application-wide dependency (`hub/src/aurafarm_hub/api/guard.py`) refuses every request that is not `GET`, `HEAD` or `OPTIONS` with 403 unless all of these hold:

- the hub is bound to a loopback address (`AURAFARM_HOST`), so `AURAFARM_ALLOW_REMOTE` never opens writes;
- the connecting client is a loopback address, so this holds however the server was started (the Vite proxy forwards the real client address with `xfwd`);
- the `Host` header is a loopback name (`127.0.0.1`, `localhost`, `::1`), which stops DNS rebinding;
- `Content-Type` is `application/json`, so a cross-site form cannot send it, and a cross-site script needs a preflight that the hub does not allow;
- `Origin`, when present, is a loopback origin. The Vite dev server on `127.0.0.1` or `localhost` passes.

## Consequences
- A reverse proxy or tunnel on this machine must forward the client address (`X-Forwarded-For`), or it must not expose the hub until auth exists.
- A hub served to the network is read-only.
- Other programs on the same machine can write. That is accepted for a single-user machine and ends with auth.
