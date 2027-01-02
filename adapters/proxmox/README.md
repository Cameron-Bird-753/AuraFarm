# Proxmox VE adapter

`proxmox` reads a Proxmox VE host (version 8 or later) read-only over its REST
API, with one API token per instance. It sends only `GET` requests, through the
SDK's HTTP client (TLS is always verified). It is multi-instance: every host is
one entry in `instances.yaml`; GlobalIds look like `proxmox:pve2:vm/105`.

## What it reads

One call, `GET /api2/json/cluster/resources` (works on standalone hosts too),
gives the entities, their state and the metrics:

| Proxmox `type` | Native id | Kind | Metrics |
|---|---|---|---|
| `node` | `node/<node>` | `node` | `cpu_usage`, `memory_used` (online nodes) |
| `qemu` | `vm/<vmid>` | `vm` | `cpu_usage`, `memory_used` (running guests) |
| `lxc` | `lxc/<vmid>` | `lxc` | `cpu_usage`, `memory_used` (running guests) |
| `storage` | `storage/<node>/<storage>` | `storage` | `disk_used`, `disk_total` |

Health uses `GET /api2/json/version` (needs 8 or later) and
`GET /api2/json/nodes` (every node must be `online`). Other item types
(`sdn`, `pool`, ...) are ignored.

The Backups and Changes pages also read the task list and the backup logs of each
node, the backup jobs, and the token's own rights. `PVEAuditor` is enough for all
of them. It is not enough to list backup files: Proxmox then answers with an empty
list. The adapter knows that from the rights, goes by the backup tasks instead, and
the page says so. Do not widen the token for it. Details:
`docs/architecture/backups-spec.md`.

## Proxmox setup (read-only)

1. Create the user `aurafarm@pve` (Datacenter -> Permissions -> Users).
2. Create an API token `hub` for it with **Privilege Separation** on.
3. Give the role `PVEAuditor` on path `/` to the user **and** to the token
   (Datacenter -> Permissions -> Add). `PVEAuditor` is read-only; Proxmox
   enforces it.

The token is shown once, in the form `aurafarm@pve!hub=<uuid>`.

## Secret

The hub reads the secret `api_token` for each instance, first as
`proxmox__<instance>__api_token`, then as plain `api_token`. In the secrets
directory that is a file named `proxmox__pve2__api_token`; as an environment
variable it is `AURAFARM_SECRET_PROXMOX__PVE2__API_TOKEN`. The value is the
whole token `USER@REALM!TOKENID=SECRET` (for example
`aurafarm@pve!hub=<uuid>`). Never commit it.

## instances.yaml

```yaml
- adapter: proxmox
  instance: pve2
  config:
    http:
      base_url: https://pve2.example.invalid   # reverse-proxy name, public certificate
- adapter: proxmox
  instance: pve1
  config:
    http:
      base_url: https://pve1.example.invalid:8006
      ca_bundle: /absolute/path/to/pve1-ca.pem  # host without a public certificate
```

`ca_bundle` must be an absolute path to an existing PEM file, otherwise the hub
fails at start. The only config key is `http` (`base_url`, optional `ca_bundle`,
`allow_http`, `timeout`).

## If it does not work

- **Up, but Discovery lists only nodes, without numbers:** the token itself has no
  rights. With Privilege Separation the role `PVEAuditor` on `/` is needed for the
  token **and** for the user.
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

Recorded responses become test fixtures. The token goes only through an
environment variable, never on the command line:

```powershell
$env:PYTHONPATH = "sdk/src"
$env:AF_AUTH = "PVEAPIToken=aurafarm@pve!hub=<uuid>"
python -m aurafarm_sdk.record `
  --base-url https://pve2.example.invalid `
  --header-env Authorization=AF_AUTH `
  --paths-file adapters/proxmox/fixtures/record-paths.txt `
  --out adapters/proxmox/fixtures/http/pve2
Remove-Item Env:AF_AUTH
```

Add `--ca-bundle <pem file>` for a host with a private certificate.

The paths file needs your node's name for the task list, and one line per backup log
(see the comments in it). Without them the contract test of the recording fails.

**Review every recording before you commit it:** it can hold lab names and
addresses. Edit or replace them with fictional values. The tests run the
contract check on every folder under `fixtures/http/`.
