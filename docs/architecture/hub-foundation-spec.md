# Hub foundation spec (battle af-m1-foundation)

Shared names for orders af-1000 to af-1005. Each order reads only the sections it names. Roadmap background: `docs/architecture/roadmap.md` ("Adapter contract", "Secrets and vaults"); decisions `docs/decisions/stack.md`, `sqlite-first.md`, `yaml-inventory.md`.

## 0. Rules for every order
- Python 3.12, type hints everywhere, pydantic v2 models (`model_config = ConfigDict(extra="forbid")` on input models), `pathlib`, no `print` in library code.
- Code is not installed as a package. pytest finds it through `pythonpath` in the root `pyproject.toml` (section 1).
- Tests never use the network or a real service; they use the demo fixtures or `tmp_path`.
- `ruff check .` and `ruff format --check .` pass; `python -m pytest -q` passes (quiet output).
- No new dependencies. Allowed imports: stdlib, fastapi, starlette, pydantic, httpx, yaml (PyYAML), uvicorn, pytest, pytest-asyncio.
- Data read from fixtures, inventory or services is untrusted text: never `eval`, never `yaml.load` without `SafeLoader` (use `yaml.safe_load`).
- Times are timezone-aware UTC (`datetime.now(UTC)`).

## 1. Layout and config (af-1000)
Root `pyproject.toml` keeps the existing `[tool.ruff]` block and adds:
```toml
[tool.ruff]
line-length = 100
target-version = "py312"
extend-exclude = ["docs"]

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP"]

[tool.pytest.ini_options]
pythonpath = ["hub/src", "sdk/src"]
testpaths = ["hub/tests", "sdk/tests"]
asyncio_mode = "auto"
addopts = "-q --import-mode=importlib"
```
Packages: `hub/src/aurafarm_hub/` (`__init__.py` with `__version__ = "0.1.0"`), `sdk/src/aurafarm_sdk/` (`__init__.py` with `CONTRACT_VERSION = 1`).

`aurafarm_hub.config.Settings` (pydantic `BaseModel`, built by `load_settings(env: Mapping[str, str] | None = None)` from environment variables, defaults shown):
| Field | Env | Default |
|---|---|---|
| `host` | `AURAFARM_HOST` | `127.0.0.1` |
| `port` | `AURAFARM_PORT` | `8470` |
| `mode` | `AURAFARM_MODE` | `demo` (only `demo` allowed for now; anything else is a clear error) |
| `repo_root` | `AURAFARM_ROOT` | the repo root (`Path(__file__).resolve().parents[3]` from `config.py`) |
| `inventory_dir` | `AURAFARM_INVENTORY` | `<repo_root>/inventory/demo` |
| `adapters_dir` | `AURAFARM_ADAPTERS` | `<repo_root>/adapters` |
| `runbooks_dir` | `AURAFARM_RUNBOOKS` | `<repo_root>/runbooks` |
| `data_dir` | `AURAFARM_DATA` | `<repo_root>/data` (not created at import time) |

`aurafarm_hub.app.create_app(settings: Settings | None = None) -> FastAPI`; routes live in `aurafarm_hub/api/` modules added with `include_router`. `GET /api/health` returns `{"status": "ok", "version": "0.1.0", "mode": "demo", "contract": 1, "run": "<random id of this run>"}`.
`python -m aurafarm_hub` (`__main__.py`) runs uvicorn with `settings.host` and `settings.port`; it refuses a host other than `127.0.0.1`/`localhost`/`::1` unless `AURAFARM_ALLOW_REMOTE=1`.

## 2. Adapter contract v1 (af-1001)
Modules in `aurafarm_sdk`:
- `ids.py`: `GlobalId` = `adapter:instance:native_id`. `format_id(adapter, instance, native_id) -> str`, `parse_id(value) -> tuple[str, str, str]` (split on the first two colons only; `native_id` may contain `:` and `/`). `adapter` and `instance` match `^[a-z0-9][a-z0-9-]{0,62}$`; `native_id` is non-empty. Invalid input raises `ValueError` naming the bad part.
- `models.py`: `HealthStatus` (str enum: `up`, `degraded`, `down`); `ErrorCode` (str enum: `unreachable`, `auth_failed`, `timeout`, `rate_limited`, `unsupported_version`, `degraded`); `Tier` (str enum: `view`, `diagnose`, `operate`, `configure`, `admin`);
  `Health(status, reason: ErrorCode | None = None, detail: str | None = None, checked_at: datetime)` (validator: `reason` required when status is not `up`);
  `Entity(id: str (valid GlobalId), kind: str, name: str, attributes: dict[str, str | int | float | bool | None] = {})`;
  `State(entity_id: str, data: dict[str, Any], observed_at: datetime)`;
  `Metric(name: str, value: float, unit: str | None = None, entity_id: str | None = None)`;
  `ActionSpec(id: str, tier: Tier, destructive: bool = False, supports_dry_run: bool = False)`;
  `Check(id: str, name: str, description: str = "")`.
- `secrets.py`: `SecretReader` Protocol: `def get(self, name: str) -> str` (implemented in af-1005).
- `adapter.py`: `Adapter` Protocol (runtime_checkable) with `adapter_id: str`, `instance: str`, `async def health(self) -> Health`. Optional async methods, discovered with `hasattr`: `discover() -> list[Entity]`, `state(entity_id) -> State`, `metrics() -> list[Metric]`, `checks() -> list[Check]`. Constructor signature every adapter class follows: `__init__(self, instance: str, config: Mapping[str, Any], secrets: SecretReader)`. Write actions, backup and restore are not part of v1.
- `manifest.py`: `Capability` (str enum: `discover`, `health`, `state`, `metrics`, `logs`, `actions`, `checks`, `widgets`, `activity`); `Manifest` with fields `id` (same pattern as the adapter part of a GlobalId), `name`, `version`, `contract` (must equal `CONTRACT_VERSION`), `entrypoint` (`"<module file stem>:<ClassName>"`, module file in the adapter folder), `category: list[str] = []`, `multi_instance: bool = False`, `config_schema: str | None`, `auth: list[str] = []`, `secrets: list[str] = []`, `network: list[str] = []`, `capabilities: list[Capability]` (must include `health`), `actions: list[ActionSpec] = []`, `widgets: list[str] = []`, `log_sources: list[dict[str, Any]] = []`, `backup: dict[str, Any] | None`, `supported_versions: str | None`. `load_manifest(path: Path) -> Manifest` raises `ManifestError` whose message names the file and the field (e.g. `adapters/x/manifest.yaml: contract: must be 1`).
- `loader.py`: `load_adapter(adapter_dir: Path) -> tuple[Manifest, type]` reads `manifest.yaml`, imports the entrypoint file with `importlib.util.spec_from_file_location` (a unique module name `aurafarm_adapter_<id>`), returns the class; a missing file or class raises `ManifestError`.
- `testing.py`: `async def contract_problems(adapter: object, manifest: Manifest) -> list[str]` checks: object satisfies `Adapter`; `health()` returns a `Health`; every declared capability has its method; `discover()` entities have valid GlobalIds whose adapter and instance parts match the adapter; entity IDs are unique; `state()` works for each discovered entity. Empty list = conforms. Any adapter's tests can call it.

## 3. Demo adapter (af-1002)
Folder `adapters/demo/`: `tests/` (pytest; af-1002 adds `"adapters"` to `testpaths`), `manifest.yaml` (id `demo`, contract 1, entrypoint `adapter:DemoAdapter`, multi_instance true, capabilities `health, discover, state, metrics, checks`, secrets `[api_key]`, network `[]`), `adapter.py`, `fixtures/<instance>.yaml`, `README.md` (what the fake lab is).
`DemoAdapter(instance, config, secrets)`: reads `fixtures/<config["fixture"]>.yaml` (default: the instance name) next to `adapter.py`; never calls `secrets.get` in v1 and makes no network calls.
Fixture file shape: `health: {status, reason?, detail?}`, `entities: [{native_id, kind, name, attributes?}]`, `states: {<native_id>: {...}}`, `metrics: [{name, value, unit?, native_id?}]`, `checks: [{id, name, description?}]`. The adapter turns `native_id` into GlobalIds `demo:<instance>:<native_id>` and sets `checked_at`/`observed_at` to now.
Fake homelab instances (fixtures): `pve1` and `pve2` (Proxmox-like nodes; both have `vm/105` so the GlobalIds must differ), `opnsense` (router; interfaces, 3 VLANs), `truenas` (`degraded`, reason `degraded`, detail "pool tank: scrub found 2 checksum errors"), `homeassistant` (`down`, reason `unreachable`). Names are generic (no real people, brands as product names only).

## 4. Inventory (af-1003)
`aurafarm_hub.inventory` (package): models `Address(ip: IPv4Address | IPv6Address, vlan: str | None = None)`, `Vlan(id, name, vid: int 1..4094, subnets: list[IPv4Network | IPv6Network])`, `Host(id, name, kind: str, addresses: list[Address] = [], entity: str | None (GlobalId))`, `Service(id, name, host: str (host id), category: str, url: str | None, ports: list[int 1..65535] = [], entity: str | None, depends_on: list[str] = [])`, `Inventory(vlans, hosts, services)` with lookup helpers `host(id)`, `service(id)`.
Files: `<dir>/vlans.yaml`, `<dir>/hosts.yaml`, `<dir>/services.yaml`, and optionally `<dir>/status.yaml` (`auth-spec.md` section 8), each a top-level list. `load_inventory(dir: Path) -> Inventory` raises `InventoryError` naming file, item id (or index) and field. Cross checks: unique ids per kind; `Service.host` and `Address.vlan` refer to existing ids; `depends_on` refers to existing services; dependency cycles are an error naming the cycle.
`dependencies(inv, service_id) -> list[str]`: all transitive dependencies, nearest first, no duplicates.
`inventory/demo/` describes the af-1002 fake lab: the 5 demo instances as hosts (with `entity` = their GlobalIds where it fits), 3 VLANs (one with an IPv6 subnet), at least 6 services with a dependency chain of depth 3 or more (e.g. a media service -> NAS share -> storage host).

## 5. Registry and services API (af-1004)
`inventory/demo/instances.yaml`: list of `{adapter: demo, instance: <name>, config: {fixture: <name>}}` for the 5 demo instances.
`aurafarm_hub.registry.Registry(settings)`: loads every adapter folder named in the instances file via `aurafarm_sdk.loader.load_adapter`, creates one object per instance (secrets: af-1005; until then a reader whose `get` raises), `health(instance_key)` with a cache (`max_age` 30 s, settable) and a hub-side timeout (`asyncio.wait_for`, 5 s, settable); a timeout returns `Health(status=down, reason=timeout)`, any other exception `Health(status=down, reason=unreachable, detail=<exception class name only>)`.
An entity whose adapter knows its own state (`entity_health`: a Proxmox guest, a Frigate camera, a Home Assistant entity) has that state, read from answers the adapter got anyway: stopped is `down` with reason `switched_off`; not seen, or older than 3 minutes, is `null` (not known), never `up`; while the instance itself is `down` its entities are too. Topology, services, history and the public status page all ask `Registry.entity_healths`; runbooks look at the network themselves. For every other entity: A service's health = the health of the instance owning `service.entity` (adapter + instance parts of the GlobalId); a service without `entity` has health `null`. So has a service whose instance is not in `instances.yaml` (in the topology such a host or service is `unknown`); the hub logs a warning at start for each of them, because the answer alone cannot tell the two apart. One request asks each instance once, up to 4 at the same time.
Endpoints (create_app wires the registry and inventory from settings; tests use the demo data):
- `GET /api/services` -> list of `{id, name, host, category, url, entity, health}`, sorted by `id`; `health` = `{status, reason, detail, checked_at}` or `null`.
- `GET /api/services/{id}` -> the same object plus `dependencies`: `[{id, name, health_status}]` in `dependencies()` order; unknown id -> 404 `{"detail": "unknown service"}`.
- `GET /api/topology` -> `{nodes: [{id, kind: vlan|host|service, label, status}], edges: [{source, target, kind: in_vlan|runs_on|depends_on}]}`; node ids are prefixed `vlan:`, `host:`, `service:`.

## 6. Secrets (af-1005)
`aurafarm_hub.secrets`: `SecretProvider` Protocol `get(name) -> str | None`. `EnvProvider(env: Mapping | None)` reads `AURAFARM_SECRET_<NAME>` (name upper-cased, `-` -> `_`). `FileProvider(directory: Path)` reads `<directory>/<name>`, strips one trailing newline, rejects names that are not `^[a-z0-9_-]+$`. `ChainProvider([...])` returns the first hit.
`ScopedSecrets(provider, allowed: set[str], adapter_id)` implements `SecretReader`: a name outside `allowed` raises `SecretAccessError`; a missing secret raises `SecretMissingError`; messages name the adapter and secret, never a value.
`redact(text: str, values: Iterable[str]) -> str` replaces every value of 4+ characters with `[redacted]`.
Settings gain `secrets_dir` (`AURAFARM_SECRETS`, default `<data_dir>/secrets`); the registry builds `ChainProvider([EnvProvider(), FileProvider(secrets_dir)])` and gives each adapter `ScopedSecrets` limited to its manifest's `secrets`. API error details pass through `redact` with all values the hub has read.
