# Hub API: instances, resources, cases and checks

The endpoints added after `hub-foundation-spec.md` section 5. The same endpoints serve demo and live mode. JSON field names are snake_case. Every endpoint except `GET /api/health` and `GET /api/status` (`auth-spec.md` section 8) needs a session: 401 `{"detail": "sign in"}` without one (`auth-spec.md` section 4). No answer carries config values, `base_url`, secret names, secrets or raw exception messages; failures are named by an error code only. Text that came from a service is untrusted and the UI renders it as plain text.

`GET /api/services` and `GET /api/services/{id}` also return `ports` (the service's listed ports, possibly empty).

## 1. `GET /api/instances`
One row per configured adapter instance, sorted by `key`.

```json
[{"key": "proxmox:sample", "adapter": "proxmox", "adapter_name": "Proxmox VE", "instance": "sample",
  "version": "0.1.0", "category": ["hypervisor"], "capabilities": ["health", "discover", "state", "metrics"],
  "health": {"status": "up", "reason": null, "checked_at": "2026-12-25T10:00:00Z"}}]
```
`health` is the registry's cached result (no `detail`). This endpoint and `GET /api/resources` ask at most 4 instances at the same time. An instance without an answer after 20 s is reported as `timeout`, here and in every route that asks several instances; one that answers something else than the contract says counts as failed, alone.

## 2. `GET /api/resources`
Built from `metrics()` of every instance whose manifest declares `metrics`.

```json
{"hosts": [{"id": "pve-sample", "name": "pve-sample", "instance": "proxmox:sample", "cpu_pct": 5.0,
            "memory_used_bytes": 4294967296, "memory_total_bytes": 34359738368, "cpu_history": [4.0, 5.0]}],
 "storage": [{"id": "proxmox:sample:storage/pve-sample/local", "name": "local", "host": "pve-sample",
              "used_bytes": 5368709120, "total_bytes": 107374182400}],
 "wan": null,
 "errors": [{"instance": "frigate:sample", "reason": "timeout"}]}
```
- A host is a `node/<name>` entity with a `cpu_usage` metric (`ratio`, sent as percent). `id` and `name` are the inventory host's when one names the entity, else the node name. Memory fields are `null` when the adapter does not report them.
- Storage is any entity with a used and a total metric (`disk_used`/`disk_total` or `storage_used`/`storage_total`). Units `bytes`, `MiB` and `GiB` are converted to bytes; other units are skipped. `host` is the inventory host of the node in the native id, else the node name (for entities that are not Proxmox nodes, the instance).
- `wan` stays `null` until an OPNsense adapter exists.
- Each call is bounded by the registry timeout. A failing instance is listed in `errors` with a code (`timeout`, `unreachable`, `auth_failed`, ...) and the others are still returned.
- Results, failures included, are cached per instance for 15 seconds.
- `cpu_history` holds up to 24 CPU samples (percent, oldest first), added by the health poller; kept in memory only.

## 3. Writes
Every request that is not `GET`, `HEAD` or `OPTIONS` first passes the request checks, else 403. `Content-Type` is `application/json`, and one of:
- local (`docs/decisions/local-writes.md`): the hub is bound to a loopback address, the client is on this machine, `Host` is a loopback name, and `Origin`, when present, is a loopback origin;
- public (`docs/decisions/local-login.md`): `AURAFARM_PUBLIC_ORIGIN` is set, `Host` is exactly its host and port, and `Origin` is exactly that address.

Then it needs a signed-in admin: 401 without a session, 403 `{"detail": "admin only"}` for a viewer. A viewer can still sign out and change their own password.

## 4. Cases
```json
{"id": 1, "title": "Docs unreachable", "service": "docs", "status": "open", "symptoms": "", "root_cause": "",
 "resolution": "", "opened_at": "2026-12-25T10:00:00Z", "resolved_at": null, "checks": ["... http docs: fail"]}
```
- `GET /api/cases?q=&status=open|resolved&limit=50` (limit 1..200): newest first. `q` searches title, service and the three text fields, ignoring ASCII case.
- `GET /api/cases/{id}`: one case, or 404.
- `POST /api/cases`: `title` (1..200) and `service` (an inventory service id) are required; `symptoms`, `root_cause`, `resolution` (each up to 4000), `status`, `checks` (up to 50 strings of up to 1000) are optional. 201 with the case.
- `PATCH /api/cases/{id}`: any subset of those fields. Becoming `resolved` sets `resolved_at`; reopening clears it.
- There is no delete. Unknown fields and unknown services are 422.

## 5. `POST /api/checks`
```json
{"kind": "port", "service": "media", "port": 8096}
```
```json
{"kind": "port", "service": "media", "port": 8096, "outcome": "pass", "detail": "Port accepts connections",
 "duration_ms": 3, "checked_at": "2026-12-25T10:00:00Z"}
```
- `kind`: `dns`, `port`, `http`, `tls`. `ping` and `traceroute` need raw sockets or a subprocess and are not built.
- `service` is an inventory service id (404 when unknown). The hub takes the target from the inventory only: the service's `url`, its host's addresses (IPv4 first) and its `ports`. A `port` that is not listed is 422; omitted, the first listed port is used. A check that needs a target the inventory does not have is 422.
- `dns`: resolve the URL's host name, else the host's name. `warn` when the answer has none of the host's inventory addresses.
- `port`: TCP connect. `warn` when slower than 1 s.
- `http`: one `GET`, redirects not followed, body never read, credentials in the URL not sent, certificate not verified (that is the `tls` check). The URL is the service's `url`, or `http(s)://<address>:<port>` when it has none or a `port` is given (`https` for 443, 8006, 8443, 8971). 2xx `pass`, 3xx and 4xx `warn`, 5xx `fail`.
- `tls`: expiry date, issuer and whether the certificate verifies. The target is an `https` `url`, else the first listed port that usually has TLS (443, 8006, 8443, 8971), else the first one that is not 80. A service whose `url` is plain `http` has no certificate: 422, and the Console does not offer the check. Expired or no handshake is `fail`; unverified or under 14 days left is `warn`. A certificate that does not name the host of the service's https address is `fail`, with "It is for another name".
- Each check has 5 seconds in total; at most 4 run at once.
- In demo mode nothing leaves the machine: the result is a fixed function of kind, service and port.

## 6. Login and users
`/api/auth/session`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/password` and `/api/users`: `auth-spec.md` section 5.

## 7. Backups and changes
`GET /api/backups` and `GET /api/changes`: `backups-spec.md` sections 5 and 6.

## 8. Runbooks
`/api/runbooks`, `/api/runbooks/{id}` and `/api/runbooks/{id}/run`: `runbooks-spec.md` section 5. A run uses the checks of section 5 and their limit.

## 9. Logs
`/api/logs`, `/api/logs/groups` and `/api/logs/status`, for admins only: `logs-spec.md` section 7.
