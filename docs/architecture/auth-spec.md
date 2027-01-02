# Login and roles (basic)

Status: spec for battle `af-m9-login` (orders af-1033 to af-1037). Basic local login: name, password, two roles. MFA,
OAuth/SSO and the roadmap's finer roles come later; section 7 says what is prepared for them and nothing more is built.
No new packages: `hashlib.scrypt`, `secrets`, `hmac` and `sqlite3` from the standard library.

## 1. Roles
- `viewer`: every read, except users and logs. `admin`: every read, every write, and user management.
- They are the first two steps of the roadmap's tiers: viewer = View, admin = all tiers. Roles are checked in the hub; the
  UI only hides what would be refused.

## 2. Settings
| Field | Env | Default | Meaning |
|---|---|---|---|
| `auth` | `AURAFARM_AUTH` | `on` | `off` is accepted only with `mode=demo` and a loopback `host`; otherwise `Settings` raises a clear error |
| `public_origin` | `AURAFARM_PUBLIC_ORIGIN` | none | the one address of the UI behind a reverse proxy, `https://name[:port]`; http, a path, a query, user info, `:443`, upper-case letters or a trailing slash are an error (a browser never sends them) |

`auth=off` together with `public_origin` is an error. With `auth=off` every request acts as the built-in admin `local` (no user row) and the write guard stays as it is today.

## 3. Store (order af-1033)
Migration `0003_auth.sql`:
- `users`: `id` integer key, `username` text unique, `role` (`admin` or `viewer`, CHECK), `disabled` 0/1, `created_at`,
  `updated_at`.
- `credentials`: `user_id` (foreign key, ON DELETE CASCADE), `kind` (`password`), `secret` (the hash), `updated_at`; primary
  key (`user_id`, `kind`).
- `sessions`: `token_hash` text key, `user_id` (foreign key, ON DELETE CASCADE), `method` (`password`), `created_at`,
  `last_seen_at`, `expires_at`; index on `user_id`.

Rules:
- Username: lower-cased, then `[a-z0-9][a-z0-9._-]{1,31}`. Password: 12 to 128 characters, any text, not trimmed; it is
  brought to Unicode form NFC (and split surrogate pairs are joined) before its length is checked and before it is hashed,
  for setting and for checking.
- Hash (`hub/src/aurafarm_hub/auth/passwords.py`): scrypt, N=2^15, r=8, p=3, 16-byte random salt, 32-byte key, `maxmem` 64 MiB,
  stored as `scrypt$32768$8$3$<salt b64>$<key b64>`. Verify reads the parameters from the stored text, accepts only
  exactly those parameters, compares with `hmac.compare_digest`, and is false for malformed text.
- Session token: `secrets.token_urlsafe(32)`. Only its SHA-256 is stored. Idle limit 7 days, absolute limit 30 days.
  `last_seen_at` is written at most every 5 minutes. An expired session, or one of a disabled user, is no session; expired
  rows are deleted at the next login. A request with the header `X-AuraFarm-Automatic` (an open page that reads again by itself)
  does not write `last_seen_at`; that is all the header does, so it can only make its own session end sooner.
- Changing a password or role, or disabling a user, deletes that user's sessions in the same transaction. A user who
  changes their own password keeps the current session.
- The last enabled admin cannot be disabled or made a viewer. The check and the change are one transaction
  (`BEGIN IMMEDIATE`), because the command line can run beside the hub. There is no delete.
- Making a session checks again, in its own transaction, that the user is enabled and that the stored hash is the one that was just
  verified, so a password change during the slow hash check cannot be overtaken.
- Every method takes `now` as an argument, as the case methods do.
- On Linux and macOS the database and its `-wal` and `-shm` files are readable by their owner only (0600), old files too, so run
  the `user` command as the same account as the hub.

Command line (`python -m aurafarm_hub user ...`, same environment variables as the hub):
`user add <name> --role admin|viewer`, `user passwd <name>`, `user list`, and `user first-admin`, which asks for a name and password only when there is no enabled admin. Each prints the database path it used. Roles and disabling are done
in the UI: an enabled admin always remains. Passwords are asked twice with `getpass`, or read as one line with `--password-stdin`; never
an argument. `main(argv=None)` means no arguments (tests call `main(env={})`); the `__main__` block passes `sys.argv[1:]`. Without a subcommand the hub starts as today. This is how the first admin is made and how a forgotten password is
reset: whoever can run it already controls the database file.

## 4. Guard (order af-1034)
`hub/src/aurafarm_hub/api/guard.py` stays the one application-wide dependency, so a new route is protected without opting in.
1. **Public routes**, an explicit list of (method, path): `GET /api/health`, `GET /api/status` (section 8),
   `GET /api/auth/session`, `POST /api/auth/login`,
   `POST /api/auth/logout`. Everything else needs a session: 401 `{"detail": "sign in"}`.
2. **Every method other than GET, HEAD and OPTIONS needs `admin`:** 403 `{"detail": "admin only"}`. Exceptions: login, logout and
   `POST /api/auth/password`. `GET /api/users` and `GET /api/logs`, with everything below them, also need `admin`.
3. **Every write, login included, passes the request checks first** (403): `Content-Type: application/json`, and one of
   - local: today's rules (loopback bind, client and Host, and a loopback Origin when one is sent);
   - public: `public_origin` is set, `Host` is exactly its host and port, and `Origin` is present and exactly `public_origin`.
     `X-Forwarded-For` must be there too (`the proxy must send X-Forwarded-For`): without it all users share the proxy's address,
     and one of them could use up the login tries of everybody. For the same reason the client address must be one that the header
     names, which is so only when uvicorn trusts the proxy (`the hub does not trust this proxy: set FORWARDED_ALLOW_IPS to its
     address`). The hub cannot tell a request that a proxy passes on with a
     loopback `Host` and without this header from a local one: the proxy must send only the configured name.
   So without `public_origin` nobody can sign in over the network, and the browser's side is always https. The way from the proxy to the
   hub is plain http: run the proxy on the hub's machine, or let the firewall open the hub's port to the proxy only.
   A request is **public** when `public_origin` is set and `Host` matches it; any other request is local. This also picks the cookie.
4. Order: request checks, then session, then role. Unknown paths (404), wrong methods (405) and malformed JSON (422) may be answered
   before the guard; they hold no data. Public routes are matched on `request.scope["path"]`.
5. `/docs`, `/redoc` and `/openapi.json` bypass app dependencies: they are switched off unless the hub is bound to loopback and
   has no `public_origin`.
6. The identity is put on `request.state.user` (`id`, `username`, `role`).
7. When `auth=on` and no store is open, a protected route answers 503 `{"detail": "login is unavailable"}`, never the data.

Cookie: `aurafarm_session`; with `public_origin` and a public Host `__Host-aurafarm_session` with `Secure`. Always `HttpOnly`,
`SameSite=Strict`, `Path=/`, no `Domain`, `Max-Age` 30 days. Each kind of request reads only its own cookie name.

Tests: a table test takes every path and method from `app.openapi()["paths"]` (`app.routes` does not list included routes; `openapi()` works
with the docs routes off), first asserts that `GET /api/services` and `POST /api/cases` are among them, sends `{}` to writes, and proves that every `/api` route outside the public list answers 401 without a
session, and that every write outside the exceptions answers 403 for a viewer. Existing tests that are not about login use
`auth="off"`; live-mode ones use a fixture in `hub/tests/conftest.py`: it puts `Store.open(":memory:")` on `app.state.store`, makes the user and the session
through the store and sets the cookie, without entering the lifespan (that would open the real database).

## 5. Login API (order af-1035)
`hub/src/aurafarm_hub/api/auth.py` and `api/users.py`. Answers of `/api/auth/*` and `/api/users*` carry `Cache-Control: no-store`.
`detail` of an error is a plain string, except for 422: there it is a list of `{"loc", "msg", "type"}`, never with the sent
values; an unknown field is named `(unknown field)`.
- `GET /api/auth/session` -> `{"auth": "on"|"off", "user": {"username", "role"} | null, "setup_needed": bool}`.
  `setup_needed` is true while no enabled admin exists.
- `POST /api/auth/login` `{"username", "password"}` -> 200 `{"user": {...}}` and the cookie. Every failure (unknown name,
  wrong password, disabled user) is the same 401 `{"detail": "wrong name or password"}`, and an unknown or disabled name
  costs one hash check too. Any text is accepted as name or password up to 256 characters each (the password counted in NFC)
  (so a badly formed name is the same 401); longer text, or text that is not valid Unicode (a lone surrogate), is 422. A
  login always makes a new token and deletes the session that the request carried.
- `POST /api/auth/logout` -> 200 `{"user": null}`, deletes the session and clears the cookie; also fine without one.
- `POST /api/auth/password` `{"current", "new"}` -> 200 `{"user": {...}}`, the same user as login answers; the current
  session stays and the user's other sessions end. Wrong `current` is 403 `{"detail": "wrong password"}` (not 401: the
  session is still good).
- `GET /api/users` -> `[{"id", "username", "role", "disabled", "created_at"}]`, by name. `POST /api/users`
  `{"username", "role", "password"}` -> 201 with the same row, or 409 `{"detail": "that name is taken"}`.
  `PATCH /api/users/{id}` with any of `role`, `disabled`, `password` -> 200 with the changed row, 404
  `{"detail": "unknown user"}`, or 409 `{"detail": "the last admin must stay"}`. Admins who set their own password this way
  keep the current session; changing their own role ends it. Unknown fields, `null`, and a name or password that breaks the
  rules of section 3 are 422. No answer ever has a hash or token.
- With `auth=off` login, password and the users routes answer 409 `{"detail": "login is off"}`, whatever the JSON body;
  logout answers 200 as usual.
- With `auth=on` and no store open, session, login and logout answer 503 `{"detail": "login is unavailable"}` too. When the
  database is locked for more than 5 s or broken, a change of users or sessions answers 503
  `{"detail": "the database did not answer, try again"}`; logout clears the cookie even then.
- **Slowing down guesses**, in memory: after 5 failures for the same (name, client address) within 15 minutes, and after 20
  failures from one client address (for IPv6 one /64 network, which one client usually owns), login answers 429 with
  `Retry-After` until the window has moved on (`{"detail": "too many failed tries"}`), without checking the password. Wrong
  `current` passwords count the same way, so `POST /api/auth/password` can answer 429 too. At most 1,000 pairs (and 1,000
  addresses) are kept, oldest dropped. A try is counted before its hash check and taken back when it succeeds, so parallel
  tries cannot pass the limit. When tries still being checked are what fills the limit, the answer is the busy one below. At
  most 3 hash checks run at once (each needs 32 MB, so 96 MB): 2 in the normal lane and 1, with 2 places to wait, in the lane
  of known clients. Known are signed-in users, this machine, and for 30 days (in memory, at most 1,000) an address or IPv6
  /64 network that sent a correct password; the limits on failures are the same for them. When
  their lane is full they try the normal one. In the normal lane, when both stay
  busy for 2 s, or 8 requests already wait for one (each holds a thread that every route needs), the answer is 429
  `{"detail": "the hub is busy"}` with `Retry-After: 2`. This holds for every route that checks or hashes a password: login,
  password, `POST /api/users`, and `PATCH /api/users/{id}` with a password. What remains: during a flood from many networks
  somebody at a new address, or anyone not signed in after a restart of the hub, has to wait until it ends or sign in on the
  hub's machine; existing sessions are not affected.
- **Log** (`aurafarm_hub.auth`): one line per sign-in, sign-out, failed sign-in, password change and user change, with who
  and the client address. A 429 is not logged. `python -m aurafarm_hub` shows it on standard error. A failed name is logged
  only when that user exists (people type passwords into the name field). Never a password, hash, token or cookie.

## 6. UI (orders af-1036 and af-1037)
- `ui/src/auth/`: a session provider around the app reads `GET /api/auth/session` once. Until it is known: "Checking sign-in...".
  Hub down: the app says `Hub unreachable`, writing is disabled with that text, and the session is read again every 5 s and
  on window focus until the hub answers; then the page starts afresh. A 401 while the hub counts as down reads the session
  again too, so a first visitor gets the first-admin command and not "You were signed out".
  A 503 `login is unavailable` from the session call: a page that says so in place of the app, and the same checking. Signed out: the login page on every route except `#/status`. Signed in: the app; the hash
  the user asked for is kept.
- All tabs share the cookie: on window focus, about every minute while the tab is visible and the hub answers, and when the hub answers `admin only`, a signed-in tab reads the session again. Another
  user or none starts the page afresh; the same user, or no answer within 10 s, changes nothing. A signed-out tab asks on focus
  too and goes on as the user who signed in elsewhere, but not while its login form holds text or a sign-in is running.
- `auth=off`: `GET /api/auth/session` answers user `local`, role `admin`, `setup_needed` false. The Users page says `Login is off` and
  requests nothing.
- `setup_needed`: the login page shows the command `python -m aurafarm_hub user add <name> --role admin` and says to run it on the
  hub's machine, with the hub's `PYTHONPATH` and `AURAFARM_*` variables.
- Login page: a form with labels, `autocomplete="username"` and `current-password`, one error line with `role="alert"`, the button
  disabled while sending, the password field cleared after a failure. 429 says when to try again.
- A 401 from any call except `POST /api/auth/login` ends the session in the provider and shows the login page with "You were signed out". The client
  (`ui/src/api/client.ts`) reports it in one place. Nothing about the session is kept in `localStorage`.
- Top bar: name, role and **Sign out**. Settings: **Change password** (current, new, repeat). Both hidden with `auth=off`, where a
  pill says `login off`.
- A viewer sees no Users and no Logs page link, and the write controls of Cases, Console and Runbooks are disabled with the line
  `Only an admin can do this`. `#/users` typed by hand shows that line.
- The status page reads only `GET /api/status` (section 8), signed in or not. While nothing is public it says `Sign in to see
  service status` to somebody who is signed out.
- Open pages read their data again by themselves (`ui-foundation-spec.md` section 4). Those reads carry `X-AuraFarm-Automatic`
  (section 3), so an open tab that nobody uses reaches the idle limit. Opening a page, **Try again**, a change and window
  focus count as use. The first 401 shows the login page and stops
  the reading.
- Users page: the real list; add user; change role; disable and enable (with a confirm step); set a new password. The table of
  the roadmap's roles stays below as "Planned roles". The sample users are removed; the `users-rbac` TODO becomes "MFA, SSO and
  the planned roles".

## 7. Prepared for later
- Another way to sign in = another `credentials.kind` and `sessions.method`. MFA = a step between the password check and making the
  session. SSO = its own route that ends in the same "make a session" function. Finer roles = new values of `users.role` and a
  tier on each route in place of "admin for every write".
- Not built now: any of these, "remember me", password reset by mail, an audit page, API tokens, serving the UI from the hub.

## 8. The public status page
An admin chooses what people without login may see, in the optional file `status.yaml` next to `services.yaml`; the hub reads it
at its start. Without the file, or with an empty list, nothing is public: that is the default.

```yaml
- service: dns            # an id from services.yaml
  name: Name lookups      # what everybody may read: 1 to 60 characters, one line
```

- `GET /api/status` needs no session and answers `{"services": [{"name", "status"}]}` in the order of the file, the same for
  everybody. `status` is `up`, `down` or `unknown` (the service has no health source). `degraded` is sent as `up`: the service
  answers, and that it has a problem is not public. Nothing else is in the answer: no id, host, address, URL, version, time,
  reason or error text. The name is shown as it is written, so do not write a host name there.
- An unknown service, one that is listed twice, a missing name or any other field stops the start with a message.
- It uses the shared health results (at most 30 s old), so visitors cannot make the hub ask a service more often than that.
- `inventory/demo/` has such a file, with invented services. In live mode the hub ignores the `status.yaml` of that
  folder, also when `AURAFARM_INVENTORY` names it, and logs a warning at start.
- Tests (`hub/tests/test_status.py`) compare the whole answer and check that the other routes stay closed.
