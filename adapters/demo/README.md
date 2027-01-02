# Demo adapter

`demo` serves a fake homelab from recorded YAML fixtures, so the hub, the UI,
CI and agents can run without a real lab or network. It is multi-instance: each
instance loads `fixtures/<fixture>.yaml`, where `<fixture>` is
`config["fixture"]` (default: the instance name). Every fixture declares health,
entities, states, metrics, checks, backups and recent changes; native ids become GlobalIds of the form
`demo:<instance>:<native_id>`.

## The fake lab

| Instance | What it is | Health | Highlights |
|---|---|---|---|
| `pve1` | Proxmox-like node | `up` | `vm/101`, `vm/105`, `local-lvm` storage |
| `pve2` | Proxmox-like node | `up` | `vm/102`, `vm/105`, `local-lvm` storage |
| `opnsense` | Router | `up` | WAN and LAN interfaces, VLANs 10/20/30 |
| `truenas` | Storage box | `degraded` | `tank` pool, scrub found 2 checksum errors |
| `homeassistant` | Home automation hub | `down` | unreachable; entities reported unavailable |

Both Proxmox nodes run `vm/105`, so their GlobalIds differ by the instance
part (`demo:pve1:vm/105` vs `demo:pve2:vm/105`).

## Fixture shape

```yaml
health: {status: up | degraded | down, reason?: <ErrorCode>, detail?: <text>}
entities:
  - {native_id: <id>, kind: <kind>, name: <name>, attributes?: {...}}
states:
  <native_id>: {...}
metrics:
  - {name: <name>, value: <number>, unit?: <text>, native_id?: <id>}
checks:
  - {id: <id>, name: <name>, description?: <text>}
```

All addresses are private (RFC 1918) or documentation (`192.0.2.0/24`,
`2001:db8::/32`) space; the lab is entirely fictional.
