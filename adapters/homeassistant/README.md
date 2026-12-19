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
