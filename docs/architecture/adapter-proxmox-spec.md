# Proxmox VE adapter spec (battle af-m6-adapters)

Shared names for orders af-1018 to af-1021: the first real adapter, `proxmox`, read-only over the Proxmox VE REST API. Each order reads only the sections it names. Decisions: `docs/decisions/adapter-http.md`, `docs/decisions/proxmox-rest-adapter.md`. Background (merged): `docs/architecture/hub-live-spec.md` sections 2 and 3 (`aurafarm_sdk.http`, `aurafarm_sdk.fixtures`), `docs/architecture/hub-foundation-spec.md` section 2 (contract v1).

## 0. Rules for every order
- The rules of `docs/architecture/hub-live-spec.md` section 0 apply: Python 3.12, type hints, no new dependencies, no network in tests (`httpx.MockTransport` or `ReplayTransport` only), TLS verification never turned off, secret values never in exceptions, `Health.detail`, fixtures or test output.
- **Read-only:** every request the adapter makes is a GET sent through `aurafarm_sdk.http.get_json`. The adapter never calls `client.post`, `put`, `patch`, `delete`, `request`, `stream` or `send`.
- One code file: the hub loads `adapters/proxmox/adapter.py` by file path (`aurafarm_sdk.loader`), so it cannot import sibling modules. All adapter code lives in `adapter.py`; shared test helpers live in `adapters/proxmox/tests/conftest.py` as pytest fixtures (pytest runs with `--import-mode=importlib`, so a test module cannot `import conftest`; a fixture may return a builder function). Tests get the adapter class through `aurafarm_sdk.loader.load_adapter(<path of adapters/proxmox>)`, as `adapters/demo/tests/` does.
- Data from Proxmox is untrusted text: read it with `dict.get`, convert with `str()` / `int()` / `float()` where needed, skip items with missing or wrongly typed key fields, never `eval`.
- Every change keeps `/opt/dev/venvs/AuraFarm/bin/python -m pytest -q`, `ruff check .` and `ruff format --check .` green.

## 1. Package, config, secret and auth (af-1018)
Folder `adapters/proxmox/`: `manifest.yaml`, `adapter.py`, `fixtures/http/sample/` (section 5), `tests/`.

`manifest.yaml`:
```yaml
id: proxmox
name: Proxmox VE
version: 0.1.0
contract: 1
entrypoint: adapter:ProxmoxAdapter
category: [hypervisor]
multi_instance: true
auth: [api_token]
secrets: [api_token]
network: ["https to the configured base_url only"]
capabilities: [health]          # af-1019 adds discover, state; af-1020 adds metrics
supported_versions: ">=8.0"
```

`class ProxmoxAdapter` (`adapter_id = "proxmox"`):
- `__init__(self, instance: str, config: Mapping[str, Any], secrets: SecretReader, *, transport: httpx.AsyncBaseTransport | None = None)`. The registry passes the first three; `transport` is for tests only.
- Config: the only top-level key is `http` (an `HttpConfig` block: `base_url`, optional `ca_bundle`, `allow_http`, `timeout`). Any other top-level key raises `ValueError` naming the key. `HttpConfig.from_config(config)` is called in `__init__`, so a bad config fails when the hub starts. The secret is **not** read in `__init__`.
- Instances: one object per `instances.yaml` entry; several instances (`pve1`, `pve2`) share the code and differ only by config and secret. Example:
  ```yaml
  - adapter: proxmox
    instance: pve2
    config:
      http:
        base_url: https://pve2.example.invalid   # the reverse-proxy name, port 443
  ```
- Secret: `api_token`, read through `secrets.get("api_token")`, which the hub resolves as `proxmox__<instance>__api_token` first, then `api_token` (af-1015). Its value is the whole Proxmox token `USER@REALM!TOKENID=SECRET` (for example `aurafarm@pve!hub=<uuid>`) and must match `^[^@\s]+@[^!\s]+![^=\s]+=\S+$` and be printable ASCII (else no HTTP header can carry it).
- `auth_headers(self) -> dict[str, str]` (public): reads the secret and returns `{"Authorization": "PVEAPIToken=<value>"}`. A secret that does not match the pattern raises `ValueError("api_token must have the form USER@REALM!TOKENID=SECRET")` (never the value).
- Every call opens a client with `async with make_client(self._http, headers=self.auth_headers(), transport=self._transport) as client:` and uses `get_json(client, path)` only. Paths (no query): `/api2/json/version`, `/api2/json/nodes`, `/api2/json/cluster/resources`; `activity()` reads more, all named in one allow-list (`backups-spec.md` section 2).
- Response envelope: Proxmox wraps every answer as `{"data": ...}`. A helper `_data(body, expected_type)` returns `body["data"]` when `body` is a dict and `data` has the expected type (`dict` for version, `list` otherwise); else it raises `AdapterHttpError(ErrorCode.DEGRADED, "unexpected response")`.

## 2. Health (af-1018)
`async def health(self) -> Health`, in this order:
1. Secret: a `LookupError` or `PermissionError` from `secrets.get` (the hub's `SecretMissingError` / `SecretAccessError` subclass these) -> `down`, reason `auth_failed`, detail `api_token secret is not configured`. The `ValueError` of a malformed token -> `down`, `auth_failed`, detail `api_token must have the form USER@REALM!TOKENID=SECRET`.
2. `GET /api2/json/version` -> `data["version"]` (a string such as `8.2.4`). Major version = the integer before the first `.`. Not a string or not parseable -> `degraded`, reason `unsupported_version`, detail `unknown Proxmox VE version`. Major below 8 -> `degraded`, `unsupported_version`, detail `Proxmox VE <version> is not supported (needs 8 or later)` with `<version>` cut to 20 characters.
3. `GET /api2/json/nodes` -> list of `{"node": str, "status": str, ...}` (items that are not dicts or have no string `node` are ignored). Empty list -> `degraded`, reason `degraded`, detail `no nodes reported`. Any node whose `status` is not `online` -> `degraded`, `degraded`, detail `nodes not online: <names, sorted, comma-separated>`. Otherwise `up`, detail `Proxmox VE <version>, <n> node(s) online` (`<version>` cut to 20 characters; node names are not in an `up` detail).
4. Any `AdapterHttpError` in steps 2-3 (including `_data`'s) -> `health_from_error(err)` (401/403 -> `down` `auth_failed`, connect error -> `down` `unreachable`, ...).
`checked_at` is always now (UTC). `health()` never raises for these cases.

## 3. Discover and state (af-1019)
Source: `GET /api2/json/cluster/resources` (one call; works on standalone hosts too). Each item has `type` and, by type, the fields below. Items of any other `type` (`sdn`, `pool`, `network`, ...) and items missing a key field are skipped.

| `type` | Key fields | native id | kind | name | attributes |
|---|---|---|---|---|---|
| `node` | `node` | `node/<node>` | `node` | `<node>` | `status`, `cpus` (`maxcpu`), `memory_bytes` (`maxmem`), `uptime_s` (`uptime`) |
| `qemu` | `vmid`, `node` | `vm/<vmid>` | `vm` | `name`, else `vm <vmid>` | `node`, `vmid`, `status`, `cpus` (`maxcpu`), `memory_bytes` (`maxmem`), `template` (bool), `tags` |
| `lxc` | `vmid`, `node` | `lxc/<vmid>` | `lxc` | `name`, else `lxc <vmid>` | same as `qemu` |
| `storage` | `storage`, `node` | `storage/<node>/<storage>` | `storage` | `<storage>` | `node`, `storage`, `plugin` (`plugintype`), `content`, `shared` (bool), `status`, `size_bytes` (`maxdisk`) |

- GlobalId = `format_id("proxmox", instance, native_id)`, e.g. `proxmox:pve2:vm/105`. VMIDs are unique per Proxmox host, so `vm/105` on `pve1` and `pve2` differ only by the instance part.
- Attribute values are scalars only (`str | int | float | bool | None`); a missing source field gives `None`; `template` and `shared` are `bool(int(value))` (Proxmox sends `0`/`1`), `None` when missing; `vmid` is an `int`; `tags` stays a string (Proxmox separates tags with `;`).
- `discover()` returns the entities sorted by `id`; a duplicate native id keeps the first.
- `async def state(self, entity_id) -> State`: an id of another adapter or instance, or one not found in a fresh `GET /api2/json/cluster/resources`, raises `KeyError(entity_id)`. `data` holds the present ones of `status`, `cpu`, `mem`, `maxmem`, `disk`, `maxdisk`, `uptime` from the matching item (numbers as numbers), `observed_at` = now (UTC).
- `AdapterHttpError` from discover or state propagates (the registry maps it).

## 4. Metrics (af-1020)
`async def metrics(self) -> list[Metric]` from one `GET /api2/json/cluster/resources`, using the section 3 native ids:
- `node` items with `status == "online"` and `qemu` / `lxc` items with `status == "running"`: `cpu_usage` (unit `ratio`, from `cpu`) and `memory_used` (unit `bytes`, from `mem`).
- Online `node` items also give `memory_total` (unit `bytes`, from `maxmem`).
- `storage` items: `disk_used` (unit `bytes`, from `disk`) and `disk_total` (unit `bytes`, from `maxdisk`).
- A metric whose source value is missing, a `bool`, or not a number is skipped. `entity_id` is the item's GlobalId. Order: by `entity_id`, then `name`.

## 5. Fixtures and tests
- Hand-written sample fixtures in the af-1017 format (`hub-live-spec.md` section 3: one JSON file per request, file name from `aurafarm_sdk.fixtures.fixture_filename`) live in `adapters/proxmox/fixtures/http/sample/` (instance `sample`, base URL `https://pve.example.invalid`). They describe a fictional host and are what the exact-value tests use, so a later owner recording never changes them:
  - `get__api2_json_version.json`: `{"version": "8.2.4", "release": "8.2", "repoid": "0000000000000000"}`.
  - `get__api2_json_nodes.json`: one node `pve-sample`, `status` `online`, with `cpu`, `maxcpu` 8, `mem`, `maxmem`, `uptime`.
  - `get__api2_json_cluster_resources.json` (af-1019): node `pve-sample`; `qemu` 100 `web-1` running, `qemu` 105 `media-1` stopped, `qemu` 9000 `tmpl-debian` stopped with `template` 1 and `tags` `base;debian`; `lxc` 101 `dns-1` running; storage `local` (`dir`, `shared` 0) and `local-lvm` (`lvmthin`); one `sdn` item and one `pool` item (both must be skipped).
- Owner recordings (not part of any order): the owner may later record the real lab with `python -m aurafarm_sdk.record` into `adapters/proxmox/fixtures/http/<instance>/` (e.g. `pve2`) using `adapters/proxmox/fixtures/record-paths.txt`; those may replace or join the sample. Tests must therefore not depend on what is in folders other than `sample`, except the contract run of af-1020 (every folder must conform).
- Other scenarios (401, connection error, old version, offline node, bad envelope, malformed token) are built inside the tests with `httpx.MockTransport`, never as committed fixture folders.
- Read-only proof (af-1018, extended by later orders): a test wraps a transport that records every request's method while `health()` (and, from af-1019, `discover()` and `state()`; from af-1020, `metrics()`) run, and asserts every method is `GET`; a second test reads `adapter.py` as text and asserts it contains none of `.post(`, `.put(`, `.patch(`, `.delete(`, `.request(`, `.stream(`, `.send(`.
- Contract: `aurafarm_sdk.testing.contract_problems(adapter, manifest)` returns `[]` for the `sample` instance (af-1019) and, from af-1020, for every folder under `fixtures/http/` (instance = folder name; the test also asserts `ReplayTransport.unmatched` is empty).

## 6. Docs and hub wiring (af-1021)
- `adapters/proxmox/README.md`: what the adapter reads (section 3 table in short), the Proxmox setup (user `aurafarm@pve`, API token `hub` with privilege separation, role `PVEAuditor` on `/` for user and token; read-only), the secret file name `proxmox__<instance>__api_token` and its value form, the `instances.yaml` example of section 1 for `pve2` plus a second instance `pve1` with `ca_bundle` for a host without a public certificate (an absolute path to an existing PEM file: `HttpConfig` refuses a missing file, so the hub fails at start), the recording command (PowerShell, PC, from the repo root: `$env:PYTHONPATH = "sdk/src"` and `$env:AF_AUTH = "PVEAPIToken=<token>"` set first, then `python -m aurafarm_sdk.record --base-url https://<host> --header-env Authorization=AF_AUTH`, and `Remove-Item Env:AF_AUTH` afterwards; `--paths-file adapters/proxmox/fixtures/record-paths.txt`, `--out adapters/proxmox/fixtures/http/<instance>`), and that recorded fixtures are reviewed by the owner before commit (lab names and addresses).
- `adapters/proxmox/fixtures/record-paths.txt`: the three paths of section 1, one per line, with a `#` comment line on top.
- `docs/architecture/overview.md`: the `adapters/<id>/` row names `demo` and `proxmox` (Proxmox VE, read-only REST); the Decisions line also names `docs/decisions/adapter-http.md` and `docs/decisions/proxmox-rest-adapter.md`; the Phases line marks `docs/work-items/PHASE-hub-mvp.md` done and names `docs/work-items/PHASE-adapters.md` as current.
- Hub wiring test `adapters/proxmox/tests/test_proxmox_hub.py`: a `Registry` built from `Settings(inventory_dir=<tmp>, adapters_dir=<repo>/adapters, secrets_dir=<tmp secrets>)` with an `instances.yaml` holding `proxmox` instances `pve1` and `pve2` and secret files `proxmox__pve1__api_token` / `proxmox__pve2__api_token` (fake values) loads both (`registry.instances["proxmox:pve1"]`, `["proxmox:pve2"]`), and each object's `auth_headers()` carries its own instance's token. The env vars `AURAFARM_SECRET_PROXMOX__PVE1__API_TOKEN`, `AURAFARM_SECRET_PROXMOX__PVE2__API_TOKEN` and `AURAFARM_SECRET_API_TOKEN` are removed with `monkeypatch.delenv(name, raising=False)` first (the env provider is read before files). If the test gives `pve1` a `ca_bundle`, it is an existing file under `tmp_path` (any content; it is only checked for existence at construction). No request is sent.
