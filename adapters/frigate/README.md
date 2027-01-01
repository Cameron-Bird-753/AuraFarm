# Frigate NVR adapter

`frigate` reads a Frigate NVR (0.14 or later) over its HTTP API on the
authenticated port. Multi-instance: each NVR is one `instances.yaml` entry;
GlobalIds look like `frigate:nvr:camera/front_door`.

## What it reads

| Source | Entities / metrics |
|---|---|
| `GET /api/stats` | `server` (version, uptime), storage mounts (`storage/<mount>`), detector speed, camera fps |
| `GET /api/config` | `camera/<name>` (enabled, detect/record, size, fps), `detector/<name>` (type) |
| `GET /api/events/summary` | `events_retained` per camera |

Camera stream settings (`ffmpeg`, `go2rtc`, `onvif`, `mqtt`, anything with
`://`) are never copied, because stream URLs can carry camera passwords.

## Frigate user and secrets

Create a dedicated Frigate user `aurafarm` with the `viewer` role (where your
Frigate version has roles). The hub reads two secrets per instance, first as
`frigate__<instance>__username` and `frigate__<instance>__password` (files in the
secrets directory, e.g. `frigate__nvr__username`), then as plain `username` and
`password`. Never commit them.

## instances.yaml and TLS

```yaml
- adapter: frigate
  instance: nvr
  config:
    http:
      base_url: https://frigate.example.invalid:8971
      ca_bundle: /absolute/path/to/frigate-ca.pem   # omit with a public certificate
```

Two set-ups work: Frigate's own port 8971 with a private certificate (set
`ca_bundle` to its CA PEM), or a reverse proxy with a public certificate
(`base_url` = the proxy name, no `ca_bundle`). `ca_bundle` must be an absolute
path to an existing PEM file, or the hub fails at start.

## Why http and port 5000 are refused

Port 5000 is Frigate's unauthenticated internal port and must not be exposed
beyond the Frigate host. The login sends a password, so any base URL that is not
`https://` is refused, even with `allow_http: true`.

## The one POST

Frigate has no API tokens. The adapter sends exactly one non-GET request,
`POST /api/login` with the user and password, and then reads with GETs on the
session cookie (kept only in the HTTP client). It changes nothing in Frigate.
See `docs/decisions/frigate-login-post.md`; tests prove nothing else is sent.

## If it does not work

- **`HTTP 302` or `invalid JSON`:** the reverse proxy most likely answers with its
  own login page. Let this name through without the proxy's login.
- **`unreachable: ConnectError` with a `ca_bundle`, on Python 3.13 or later only:**
  since 3.13 Python checks certificates more strictly. The CA certificate needs
  `basicConstraints` marked critical, `keyUsage` and a Subject Key Identifier, the
  server certificate an Authority Key Identifier; an older private CA may lack some
  of them. Create a new CA and certificate, or use a public certificate.
  Verification cannot be turned off.
- **`timeout`:** the hub stops every call after 5 seconds. A higher `timeout` in
  `instances.yaml` has no effect; the hub logs a warning about it at start.

## Recording fixtures (owner, PowerShell, repo root)

The recorder only sends GETs, so it uses the cookie of a logged-in browser
session of the `aurafarm` user. The secret only ever sits in `AF_COOKIE`:

```powershell
$env:PYTHONPATH = "sdk/src"
$env:AF_COOKIE = "frigate_token=<jwt>"
python -m aurafarm_sdk.record `
  --base-url https://frigate.example.invalid:8971 `
  --header-env Cookie=AF_COOKIE `
  --paths-file adapters/frigate/fixtures/record-paths.txt `
  --out adapters/frigate/fixtures/http/nvr `
  --redact-key go2rtc --redact-key ffmpeg --redact-key mqtt --redact-key onvif
Copy-Item adapters/frigate/fixtures/http/sample/post__api_login.json adapters/frigate/fixtures/http/nvr/
Remove-Item Env:AF_COOKIE
```

Add `--ca-bundle <pem file>` for a private certificate, and log the browser
session out afterwards. **Review every recorded file before you commit it:** it
can hold lab names and addresses. The tests run the contract and the
stream-credential guard on every folder under `fixtures/http/`.
