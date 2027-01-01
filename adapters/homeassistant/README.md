# Home Assistant adapter

`homeassistant` reads a Home Assistant (HA) instance (2024.1 or later) read-only
over its REST API, with one long-lived access token per instance. It sends only
`GET` requests, all through one helper (`_get`) that allows just these paths:

| Path | Used for |
|---|---|
| `GET /api/` | health (is the API running) |
| `GET /api/config` | health (recovery/safe mode, core state, version) |
| `GET /api/states` | discovery and metrics (later orders) |
| `GET /api/states/<entity_id>` | entity state (later orders) |

It never calls HA services, templates or events. Multi-instance: each HA is one
entry in `instances.yaml`; GlobalIds look like `homeassistant:ha:light.kitchen`.

## HA user and secret

Create a **non-admin** HA user (for example `aurafarm`) and a long-lived access
token for it (Profile -> Security). A non-admin token can still call services, so
the read-only rule is enforced by the adapter and its tests, not by HA.

The hub reads the secret `token` for each instance, first as
`homeassistant__<instance>__token` (a file of that name in the secrets
directory, for instance `homeassistant__ha__token`), then as plain `token`. The
file holds only the token. Never commit it.

## instances.yaml

```yaml
- adapter: homeassistant
  instance: ha
  config:
    http:
      base_url: https://ha.example.invalid
      # ca_bundle: /absolute/path/to/ha-ca.pem   # absolute path to an existing PEM file, or the hub fails at start
    # domains: [light, sensor, switch]
```

Config keys: `http` (required: `base_url`, optional `ca_bundle`, `allow_http`,
`timeout`) and `domains` (optional list of entity domains matching
`^[a-z0-9_]+$`; default: `binary_sensor`, `climate`, `cover`, `fan`, `light`,
`lock`, `sensor`, `switch`, `update`). Any other key is refused.

## Recording fixtures from your lab

Recorded responses become test fixtures: the tests then also run `health()` and
`discover()` on your own folder. PowerShell, on the PC, from the repo root. The
token only ever sits in `AF_AUTH`:

```powershell
$env:PYTHONPATH = "sdk/src"
$env:AF_AUTH = "Bearer " + (Get-Content -Raw <path of the secret file homeassistant__ha__token>).Trim()
python -m aurafarm_sdk.record `
  --base-url https://ha.example.invalid `
  --out adapters/homeassistant/fixtures/http/ha `
  --paths-file adapters/homeassistant/fixtures/record-paths.txt `
  --header-env Authorization=AF_AUTH `
  --redact-key latitude --redact-key longitude --redact-key elevation `
  --redact-key gps_accuracy --redact-key entity_picture `
  --redact-key entity_picture_local `
  --redact-key external_url --redact-key internal_url
Remove-Item Env:AF_AUTH
```

Add `--ca-bundle <pem file>` for a host with a private certificate. Edit
`record-paths.txt` first: uncomment `/api/states/<entity_id>` lines for the
entities whose state you want recorded.

**Review every recorded file before you commit it.** It can hold room, device
and person names; edit or replace them with fictional values.
