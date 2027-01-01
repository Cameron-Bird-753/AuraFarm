# Home Assistant adapter spec (battle af-m7-adapters)

Shared names for orders af-1024 to af-1026: a read-only Home Assistant (HA) REST adapter in `adapters/homeassistant/`. Each order reads only the sections it names. Builds on `docs/architecture/hub-live-spec.md` sections 1-3 (instance secrets, `aurafarm_sdk.http`, `aurafarm_sdk.fixtures`) and `docs/decisions/adapter-http.md` (all merged).

## 0. Rules for every order
- The rules of `docs/architecture/hub-live-spec.md` section 0 apply (Python 3.12, type hints, pydantic v2, UTC times, no new dependencies, TLS never off, no secret value in exceptions, logs, `Health.detail`, fixtures or test output, tests never open a connection).
- **Read-only:** the adapter sends only `GET` requests, only to the paths of section 2, only through `aurafarm_sdk.http.get_json`. It never calls `client.post`, `put`, `patch`, `delete`, `request`, `send` or `stream`, and never calls HA services (`/api/services/...`), templates (`/api/template`), events, config checks or any other endpoint. The HA token of a non-admin user can still call services, so this rule is the only thing keeping the adapter read-only; section 5 proves it in tests.
- Data from HA (names, states, attributes) is untrusted text: never evaluated, only copied into model fields.
- No hub code changes: the registry loads `adapters/homeassistant/` from `instances.yaml` like the demo adapter.
- One code file: the hub loads `adapters/homeassistant/adapter.py` by file path (`aurafarm_sdk.loader`), so it cannot import sibling modules; all adapter code lives in `adapter.py`. Tests get the adapter class through `aurafarm_sdk.loader.load_adapter(<path of adapters/homeassistant>)`, as `adapters/demo/tests/` does, and reach module-level names (`_get`, `ALLOWED_PATHS`, `ENTITY_ID_PATTERN`, `DEFAULT_DOMAINS`, `safe_attributes`) through `sys.modules[adapter_class.__module__]`. pytest runs with `--import-mode=importlib`, so a test module cannot `import conftest`: shared test helpers live in `adapters/homeassistant/tests/conftest.py` as pytest fixtures (a fixture may return a builder function).
- Capability tests check membership (`"health" in manifest.capabilities`), not the exact list, so a later order that adds capabilities does not edit them.
- A test that sets `http.ca_bundle` points it at an existing file under `tmp_path` (`HttpConfig` refuses a missing file).

## 1. Folder, manifest, config, secret (af-1024)
Files: `adapters/homeassistant/manifest.yaml`, `adapter.py`, `README.md`, `fixtures/http/sample/*.json`, `tests/test_homeassistant_*.py` (test file names start with `test_homeassistant_` so they never clash with other adapters' test names).

Manifest:
```yaml
id: homeassistant
name: Home Assistant
version: 0.1.0
contract: 1
entrypoint: adapter:HomeAssistantAdapter
category: [home-automation]
multi_instance: true
auth: [bearer-token]
secrets: [token]
network: [https]
capabilities: [health]          # af-1025 adds discover, state, metrics
supported_versions: ">=2024.1"
```

Constructor: `HomeAssistantAdapter(instance, config, secrets, *, transport: httpx.AsyncBaseTransport | None = None)`; `adapter_id = "homeassistant"`. `transport` is for tests only (the registry passes three positional arguments). Global IDs: `homeassistant:<instance>:<native_id>`.

Config (`HaConfig`, pydantic, `extra="forbid"`, built from the instance's `config` mapping):
- `http`: the `aurafarm_sdk.http.HttpConfig` block (`HttpConfig.from_config(config)`), required.
- `domains: list[str]` (optional): entity domains to discover. Each must match `^[a-z0-9_]+$`. Default `DEFAULT_DOMAINS = ("binary_sensor", "climate", "cover", "fan", "light", "lock", "sensor", "switch", "update")`. An empty list is an error (`domains must not be empty`).
- Any other top-level key is an error naming the key (pydantic's extra-forbidden error is fine if the message names it).
- Config errors raise `ValueError` from the constructor (the registry then fails loudly at load, like a bad manifest).

Secret: `token` (instance file `homeassistant__<instance>__token`), read with `secrets.get("token")` at call time, never in the constructor, never stored on `self`; surrounding whitespace is stripped. Sent as header `Authorization: Bearer <token>`. If `secrets.get` raises (`LookupError` or `PermissionError`), `health()` returns `down`, reason `auth_failed`, detail `secret 'token' not available` (fixed text, not the exception message); `discover`, `state` and `metrics` raise `AdapterHttpError(ErrorCode.AUTH_FAILED, "secret 'token' not available")`. A token that no HTTP header can carry (not ASCII, a line break or a space inside) is reported the same way, before any request, with detail `secret 'token' is not one line of plain ASCII without spaces`.

One client per public method call: `async with make_client(cfg.http, headers=..., transport=self._transport) as client:`.

## 2. Endpoints (the complete list)
| Path | Used by | HA returns (shape the adapter relies on) |
|---|---|---|
| `GET /api/` | health | `{"message": "API running."}` |
| `GET /api/config` | health, discover (`core`), state(`core`) | object: `version` (str, e.g. `"2025.12.1"`), `state` (str, `"RUNNING"` when ready; may be missing on old versions), `safe_mode` / `recovery_mode` (bool, may be missing), `time_zone` (str), `components` (list of str), plus fields the adapter ignores (`latitude`, `longitude`, `elevation`, `location_name`, `config_dir`, `external_url`, `internal_url`, `allowlist_external_dirs`, ...) |
| `GET /api/states` | discover, metrics | list of state objects: `entity_id` (`<domain>.<object_id>`), `state` (str), `attributes` (object), `last_changed`, `last_updated` (ISO strings), `context` (ignored) |
| `GET /api/states/<entity_id>` | state | one state object; 404 when the entity does not exist |

`ALLOWED_PATHS`: a module constant used by the adapter's single `_get(client, path)` helper; `_get` refuses (raises `ValueError`) any path that is not `/api/`, `/api/config`, `/api/states`, or `/api/states/` followed by a valid entity id (`ENTITY_ID_PATTERN = r"^[a-z0-9_]+\.[a-z0-9_]+$"`). Every request goes through `_get`.

Areas, devices and integrations are not on the HA REST API (only on its WebSocket API and the `/api/template` POST): out of scope; the MCP proxy path (`docs/decisions/mcp-proxy.md`, later) may add them.

## 3. Health (af-1024)
1. Read the token (section 1).
2. `GET /api/`: an `AdapterHttpError` -> `health_from_error(err)`. A body that is not an object with a `message` key -> `degraded`, reason `degraded`, detail `unexpected response`.
3. `GET /api/config` (errors as in 2). Then, first match wins:
   - `recovery_mode` is true -> `degraded`, reason `degraded`, detail `recovery mode`.
   - `safe_mode` is true -> `degraded`, reason `degraded`, detail `safe mode` (since HA 2023.12 the old safe mode is called recovery mode, and safe mode means HA started without custom integrations; both are reported as degraded).
   - `state` present and not `"RUNNING"` -> `degraded`, reason `degraded`, detail `core state <STATE>` where `<STATE>` is the value cut to 32 characters and kept only if it matches `^[A-Z_]+$` (else `core state unknown`).
   - `version` missing or its first dot part is not an integer year -> `degraded`, reason `unsupported_version`, detail `version unknown`; year < 2024 -> `degraded`, reason `unsupported_version`, detail `version <version cut to 32 chars>`.
   - otherwise `up`, detail `Home Assistant <version cut to 32 chars>`.
4. `checked_at` = now (UTC).

## 4. Discover, state, metrics (af-1025)
Shared filter `safe_attributes(attrs) -> dict[str, str | int | float | bool | None]`: keeps only the keys of `ALLOWED_ATTRIBUTES = ("friendly_name", "device_class", "unit_of_measurement", "state_class")`, and only when the value is a `str`, `int`, `float`, `bool` or `None`. It is an allow-list because integrations put signed URLs, stream passwords and positions under names of their own (`media_content_id`, `stream_source`, `still_image_url`, `event_picture`, ...). The hub uses no other attribute today; an order that needs one adds its name here. Every string that leaves the adapter (these attributes, and `state` and the time fields of a state object) is dropped when it holds a URL (`://`), anything `aurafarm_sdk.fixtures.redact_text` would replace, or 32 or more hex digits in a row: a dropped attribute is left out, a dropped `state` is `None`. Strings longer than 256 characters are cut to 256.

`discover()`:
- One entity for the HA core: native id `core`, kind `homeassistant`, name `Home Assistant`, attributes `{"version": <version or None>}` (from `/api/config`).
- One entity per state object of `/api/states` whose `entity_id` matches `ENTITY_ID_PATTERN` and whose domain (part before `.`) is in `domains`: native id = the `entity_id` (e.g. `light.kitchen`, so the GlobalId is `homeassistant:ha:light.kitchen`), kind = the domain, name = `attributes.friendly_name` if it is a non-empty string (cut to 128), else the `entity_id`, attributes = `{"domain": <domain>}` plus, when present as strings, `device_class` and `unit` (from `unit_of_measurement`). Other entries are skipped (never an error). Sorted by id; no duplicates.

`state(entity_id)`:
- The id must be a GlobalId of this adapter and instance, else `KeyError(entity_id)`.
- Native id `core`: `GET /api/config` -> `State(data={"version", "state", "recovery_mode", "safe_mode", "time_zone", "components": <count of components>})` (missing values become `None`).
- Otherwise the native id must match `ENTITY_ID_PATTERN` (else `KeyError`, no request: this stops path tricks such as `../services`), then `GET /api/states/<native id>`; HTTP 404 (`AdapterHttpError` with detail `HTTP 404`) -> `KeyError(entity_id)`. `data = {"state": <state>, "last_changed": ..., "last_updated": ..., "attributes": safe_attributes(attributes)}`.
- `observed_at` = now (UTC).

`metrics()` (one `GET /api/states`, same domain filter as discover):
- `entities_total` (unit `count`): matching entities; `entities_unavailable` (unit `count`): those whose state is `unavailable` or `unknown`.
- One metric per matching `sensor.*` entity whose state parses as a finite float and whose `unit_of_measurement` is a string: name = the `entity_id`, value, unit, `entity_id` = its GlobalId.

## 5. Read-only proof, fixtures and recording (af-1024 to af-1026)
- **Sample fixtures** (hand-written, fictional, af-1024/af-1025): `adapters/homeassistant/fixtures/http/sample/`, file names and format of `hub-live-spec.md` section 3 (use `aurafarm_sdk.fixtures.fixture_filename`). Instance name in tests: `sample`. Contents: `/api/`, `/api/config` (version `2025.12.1`, state `RUNNING`, `latitude`/`longitude` present with documentation values so the tests prove they never reach output), `/api/states` with at least: a light, a switch, a numeric sensor with unit, a non-numeric sensor, an `unavailable` binary_sensor, a `camera.*` with `access_token: "<redacted>"` and `entity_picture`, a `person.*` with `latitude`/`longitude`, an `automation.*` (filtered out by default domains); one `/api/states/<entity_id>` file per default-domain entity in `/api/states`, plus one each for the `camera.*` and `person.*` entities (so tests can run `state()` on them with `domains: [camera, person]`). Names generic, hosts `example.invalid`, addresses RFC 1918 or `192.0.2.0/24`. No sensitive key holds anything but `"<redacted>"` (the af-1017 guard checks).
- **Request log** (af-1026): tests wrap `ReplayTransport` in a transport that records `(method, path)` of every request; running `health`, `discover`, `metrics` and `state` for every discovered entity must give only `GET` and only paths `_get` allows.
- **Static check** (af-1026): a test parses `adapters/homeassistant/adapter.py` with `ast` and fails if it contains an attribute call named `post`, `put`, `patch`, `delete`, `request`, `send` or `stream`, or a string constant starting with `/api/services`, `/api/template`, `/api/events` or `/api/config/` (with the trailing slash).
- **Recorded folders** (af-1026): a test runs `health()` and `discover()` against every folder in `fixtures/http/` (the sample folder now, an owner-recorded `fixtures/http/<instance>/` later) with `transport.unmatched == []` and valid GlobalIds for that folder's instance name. Exact-value tests stay on `sample`.
- **Paths file** (af-1026): `adapters/homeassistant/fixtures/record-paths.txt` for `python -m aurafarm_sdk.record --paths-file`: `/api/`, `/api/config`, `/api/states`, and commented example lines `# /api/states/light.example` the owner edits.
- **README** (af-1024 writes, af-1026 completes): what the adapter reads, the inventory snippet below, the non-admin user, the secret file name, and the recording command with these redact keys: `--redact-key latitude --redact-key longitude --redact-key elevation --redact-key gps_accuracy --redact-key entity_picture --redact-key entity_picture_local --redact-key external_url --redact-key internal_url` and `--header-env Authorization=AF_AUTH`. The command is PowerShell on the PC, from the repo root: `$env:PYTHONPATH = "sdk/src"` and `$env:AF_AUTH = "Bearer " + (Get-Content -Raw <secret file>).Trim()` set first (the token only ever sits in `AF_AUTH`), then `python -m aurafarm_sdk.record --base-url https://<host> --out adapters/homeassistant/fixtures/http/<instance> --paths-file adapters/homeassistant/fixtures/record-paths.txt --header-env Authorization=AF_AUTH <redact keys>` (`--ca-bundle <pem>` optional), then `Remove-Item Env:AF_AUTH`. The owner reviews every recorded file before committing (room, device and person names).
- **Overview** (af-1026): add `homeassistant` to the `adapters/<id>/` row of `docs/architecture/overview.md` (af-m6's af-1021 made it name `demo` and `proxmox` and edited the Decisions and Phases lines); no other line of the file changes.

```yaml
- adapter: homeassistant
  instance: ha
  config:
    http:
      base_url: https://ha.example.invalid
      # ca_bundle: E:/hobbies/Homelab/aurafarm-secrets/ca/ha-ca.pem   # absolute path to an existing PEM file, or the hub fails at start
    # domains: [light, sensor, switch]
```
