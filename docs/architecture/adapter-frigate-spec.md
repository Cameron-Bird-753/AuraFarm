# Frigate NVR adapter spec (battle af-m8-adapters)

Shared names for orders af-1030 to af-1032: the read-only adapter `frigate` for Frigate NVR (0.14 or later), over Frigate's HTTP API on its authenticated port. Each order reads only the sections it names. Decisions: `docs/decisions/adapter-http.md`, `docs/decisions/frigate-login-post.md`. Background (merged): `docs/architecture/hub-live-spec.md` sections 2 and 3 (`aurafarm_sdk.http`, `aurafarm_sdk.fixtures`); the Proxmox adapter `adapters/proxmox/` (af-1018..af-1021, when on main) is the model for layout and tests.

Frigate API facts this spec relies on are listed in section 8; items marked **verify** are taken from Frigate's documentation and source as the planner knows them and were not checked against the owner's Frigate. The code must follow this spec; a later owner recording settles the verify items.

## 0. Rules for every order
- The rules of `docs/architecture/hub-live-spec.md` section 0 apply: Python 3.12, type hints, no new dependencies, no network in tests (`httpx.MockTransport` or `ReplayTransport` only), TLS verification never turned off, secret values (username, password, the session cookie) never in exceptions, `Health.detail`, entity attributes, state data, fixtures or test output.
- **Read-only, one exception:** the adapter sends exactly one kind of non-GET request: `POST /api/login` (section 2). Every other request is a GET through `aurafarm_sdk.http.get_json`. The adapter never calls `put`, `patch`, `delete`, `request`, `stream` or `send`, and `client.post` appears once in `adapter.py`, inside the login method.
- One code file: the hub loads `adapters/frigate/adapter.py` by file path (`aurafarm_sdk.loader`), so it cannot import sibling modules. All adapter code lives in `adapter.py`; shared test helpers live in `adapters/frigate/tests/conftest.py` as pytest fixtures (pytest runs with `--import-mode=importlib`, so a test module cannot `import conftest`; a fixture may return a builder function). Tests get the adapter class through `aurafarm_sdk.loader.load_adapter(<path of adapters/frigate>)`, as `adapters/demo/tests/` does.
- Manifest tests check capabilities by membership (`"health" in caps`), not as an exact list, so a later order that adds a capability does not have to rewrite an earlier test.
- Data from Frigate is untrusted text: read it with `dict.get`, convert with `str()` / `int()` / `float()` where needed, skip items with missing or wrongly typed key fields, never `eval`. Never copy camera stream settings (`ffmpeg`, `go2rtc`, `onvif`, `mqtt` blocks or any string with `://`) into entities, state or metrics: stream URLs may carry camera passwords.
- Every change keeps `/opt/dev/venvs/AuraFarm/bin/python -m pytest -q`, `ruff check .` and `ruff format --check .` green.

## 1. Package, config and secrets (af-1030)
Folder `adapters/frigate/`: `manifest.yaml`, `adapter.py`, `fixtures/http/sample/` (section 5), `tests/`.

`manifest.yaml`:
```yaml
id: frigate
name: Frigate NVR
version: 0.1.0
contract: 1
entrypoint: adapter:FrigateAdapter
category: [nvr, cameras]
multi_instance: true
auth: [password]
secrets: [username, password]
network: ["https to the configured base_url only"]
capabilities: [health]          # af-1031 adds discover, state; af-1032 adds metrics
supported_versions: ">=0.14"
```

`class FrigateAdapter` (`adapter_id = "frigate"`):
- `__init__(self, instance: str, config: Mapping[str, Any], secrets: SecretReader, *, transport: httpx.AsyncBaseTransport | None = None)`. The registry passes the first three; `transport` is for tests only.
- Config: the only top-level key is `http` (an `HttpConfig` block: `base_url`, optional `ca_bundle`, `allow_http`, `timeout`). Any other top-level key raises `ValueError` naming the key. `HttpConfig.from_config(config)` runs in `__init__`. A `base_url` that does not start with `https://` raises `ValueError("frigate needs an https base_url: the login sends a password")`, even with `allow_http: true`. Secrets are **not** read in `__init__`.
- Both TLS set-ups the owner may choose work without code changes: Frigate's own port 8971 with a private certificate (`ca_bundle` = its CA PEM), or a reverse proxy with a public certificate (`base_url` = the proxy name, no `ca_bundle`). Example:
  ```yaml
  - adapter: frigate
    instance: nvr
    config:
      http:
        base_url: https://frigate.example.invalid:8971
        ca_bundle: /path/to/frigate-ca.pem    # omit with a public certificate
  ```
  `ca_bundle` must be an absolute path to an existing PEM file: `HttpConfig` refuses a missing file, so the hub fails at start. Tests that set `ca_bundle` use a real file under `tmp_path` (any content; existence is checked at construction, and the lazy client is not made in a config test).
- Secrets: `username` and `password`, read through `secrets.get(...)`; the hub resolves `frigate__<instance>__username` first, then `username` (af-1015). The Frigate user should have the `viewer` role (section 8).

## 2. Session: login and cookie (af-1030)
- One `httpx.AsyncClient` per adapter object, made lazily on first use with `make_client(self._http, transport=self._transport)` (no auth headers) and kept for later calls, so the adapter does not log in on every health poll. `async def aclose(self) -> None` closes it (tests call it; the registry does not yet).
- `async def _login(self, client) -> None`: reads both secrets, then `client.post("/api/login", json={"user": <username>, "password": <password>})`. Frigate answers with a `Set-Cookie` holding a JWT (cookie `frigate_token`); httpx keeps it in the client's cookie jar and sends it on later requests, including refreshed cookies Frigate sets on later responses. The adapter never reads, logs or returns the cookie value.
- Login errors map like `get_json` (spec `hub-live-spec.md` section 2) and raise `AdapterHttpError`: timeout -> `timeout`, other transport errors -> `unreachable` (detail = exception class name), 400/401/403 -> `auth_failed` (detail `login failed`), 429 -> `rate_limited`, other non-2xx -> `degraded` with `HTTP <status>`. The response body is never read into a detail.
- `async def _get(self, path, params=None) -> Any`: logs in first if no login has succeeded yet, then `get_json`. If that raises `auth_failed` (expired session), it logs in again **once** and retries the GET once; a second `auth_failed` propagates. A login runs under an `asyncio.Lock`, so two concurrent calls log in once.
- Secret errors: a `LookupError` or `PermissionError` from `secrets.get` (the hub's `SecretMissingError` / `SecretAccessError` subclass these) becomes `AdapterHttpError(ErrorCode.AUTH_FAILED, "frigate username or password secret is not configured")`, before any request.

## 3. Health (af-1030)
`async def health(self) -> Health`, in this order (every `AdapterHttpError` -> `health_from_error(err)`; `checked_at` always now UTC; `health()` never raises for these cases):
1. `GET /api/stats` (logs in first). Version = `stats["service"]["version"]` (string such as `0.14.1-f4f3cfa`); its leading `<major>.<minor>` is parsed with the regex `^(\d+)\.(\d+)`. Missing or unparseable -> `degraded`, reason `unsupported_version`, detail `unknown Frigate version`. Below 0.14 -> `degraded`, `unsupported_version`, detail `Frigate <major>.<minor> is not supported (needs 0.14 or later)`.
2. `GET /api/config`. Enabled cameras = keys of `config["cameras"]` whose `enabled` is not `false` (missing = enabled). No enabled camera -> `degraded`, reason `degraded`, detail `no enabled cameras`.
3. An enabled camera is *without frames* when it is missing from `stats["cameras"]` or its `camera_fps` is not a number above 0. Any -> `degraded`, reason `degraded`, detail `<k> of <n> cameras without frames` (counts only, no names).
4. Otherwise `up`, detail `Frigate <major>.<minor>, <n> cameras` (`<n>` = enabled cameras).

## 4. Discover and state (af-1031)
Sources: `GET /api/config` and `GET /api/stats` (one each per call). Entities (GlobalId = `format_id("frigate", instance, native_id)`), sorted by `id`:

| native id | kind | name | attributes | source |
|---|---|---|---|---|
| `server` | `nvr` | `Frigate` | `version` (the full version string, cut to 40 characters) | stats `service` |
| `camera/<name>` | `camera` | `<name>` | `enabled`, `detect_enabled` (`detect.enabled`), `record_enabled` (`record.enabled`), `width`, `height`, `detect_fps` (from `detect`) | config `cameras` |
| `detector/<name>` | `detector` | `<name>` | `type` (config `detectors.<name>.type`) | config `detectors` |
| `storage/<mount>` | `storage` | the mount path | `mount_type` | stats `service.storage` keys; `<mount>` = the key without its leading `/` (`/media/frigate/recordings` -> `storage/media/frigate/recordings`) |

- Attribute values are scalars only; a missing or non-scalar source field gives `None`. Names are the config keys; an empty key, or an entry whose value is not a mapping, is skipped.
- `async def state(self, entity_id) -> State`: an id of another adapter or instance, or one not found among a fresh `discover()`'s ids, raises `KeyError(entity_id)`. `data` by kind: `server`: `version`, `uptime_s` (`service.uptime`), `latest_version`; `camera/<name>`: `enabled`, `camera_fps`, `process_fps`, `detection_fps`, `skipped_fps` from `stats["cameras"][<name>]` (`None` each when the camera is missing there, e.g. disabled); `detector/<name>`: `inference_speed_ms` (`stats["detectors"][<name>]["inference_speed"]`, `None` when missing); `storage/<mount>`: `total_mib`, `used_mib`, `free_mib`. Numbers stay numbers; `observed_at` = now (UTC).
- `AdapterHttpError` from discover or state propagates (the registry maps it).

## 5. Fixtures and tests
- Hand-written sample fixtures in the af-1017 format (`hub-live-spec.md` section 3; file names from `aurafarm_sdk.fixtures.fixture_filename`) live in `adapters/frigate/fixtures/http/sample/` (instance `sample`, base URL `https://frigate.example.invalid:8971`). They describe a fictional NVR and are what the exact-value tests use:
  - `post__api_login.json` (af-1030): `{"method": "POST", "path": "/api/login", "query": {}, "status": 200, "body": {"message": "Login successful"}}`.
  - `get__api_stats.json` (af-1030): `service` with `version` `0.14.1-f4f3cfa`, `uptime`, `latest_version`, `storage` for `/media/frigate/recordings`, `/media/frigate/clips`, `/tmp/cache` (`total`, `used`, `free`, `mount_type`); `cameras` `front_door` and `back_yard` with `camera_fps` 5.0, `process_fps`, `detection_fps`, `skipped_fps`; `detectors` `coral` with `inference_speed` 8.5.
  - `get__api_config.json` (af-1030): `cameras` `front_door`, `back_yard` (enabled) and `porch` (`enabled: false`, absent from stats), each with `detect` (`enabled`, `width`, `height`, `fps`, e.g. `true`, 1280, 720, 5) and `record` (`enabled`); `front_door` also has `ffmpeg.inputs[0].path` = `rtsp://*:*@192.0.2.10:554/stream1` (the form Frigate returns, section 8), so tests can prove it is never copied; `detectors` `coral` with `type` `edgetpu`; `mqtt` with `enabled` and `host` only.
  - `get__api_events_summary.json` (af-1032): section 6.
- `ReplayTransport` answers with the status and JSON body only (no headers), so on replay the login sets no cookie; that is fine (replay does not check cookies). Cookie tests use `httpx.MockTransport` with a `Set-Cookie` response header. A forced re-login in a replay test wraps `ReplayTransport` in a small transport that answers the first GET with 401 and passes everything else on.
- Owner recordings (not part of any order): the owner may later record the real Frigate into `adapters/frigate/fixtures/http/<instance>/` (e.g. `nvr`) with `adapters/frigate/fixtures/record-paths.txt` and copy `post__api_login.json` from `sample` there (the recorder only GETs). Tests must not depend on folders other than `sample`, except the every-folder runs below.
- Other scenarios (401 on login, expired session, connection error, old version, camera without frames, no enabled cameras, missing secret) are built inside the tests with `httpx.MockTransport` (or a copy of a sample file changed in `tmp_path`), never as committed fixture folders.
- **Login-only-POST proof** (af-1030, extended by later orders): a test wraps a transport that records every request's method and path while `health()` (from af-1031 also `discover()` and `state()` of every entity; from af-1032 `metrics()`) run, including a forced re-login, and asserts every request is a GET except `POST /api/login`; a second test reads `adapter.py` as text and asserts `.post(` occurs exactly once and none of `.put(`, `.patch(`, `.delete(`, `.request(`, `.stream(`, `.send(` occur.
- **Stream-credential guard** (af-1030): a test scans every JSON file under `adapters/frigate/fixtures/http/` and fails on any string with a URL userinfo (`<scheme>://<userinfo>@`) other than `*:*` or `<redacted>`; a unit test proves the scan on a clean and a leaking `tmp_path` file. (The SDK guard checks keys only; stream URLs hide passwords inside values.)
- Contract: `aurafarm_sdk.testing.contract_problems(adapter, manifest)` returns `[]` for the `sample` folder (af-1031) and, from af-1032, for every folder under `fixtures/http/` (instance = folder name), with `ReplayTransport.unmatched` empty.

## 6. Metrics and events summary (af-1032)
`async def metrics(self) -> list[Metric]` from one `GET /api/stats` and one `GET /api/events/summary`, using the section 4 native ids:
- Per camera in `stats["cameras"]`: `camera_fps`, `process_fps`, `detection_fps` (unit `fps`).
- Per detector in `stats["detectors"]`: `inference_speed` (unit `ms`).
- Per mount in `stats["service"]["storage"]`: `storage_used` and `storage_total` (unit `MiB`, from `used` and `total`).
- Events: `/api/events/summary` returns a list of rows with `camera` (str) and `count` (int) among other fields (section 8). Per camera, `events_retained` = sum of `count` (no unit), `entity_id` = the camera's GlobalId. Rows with a missing or wrongly typed `camera` or `count` are skipped; a body that is not a list gives no event metrics (other metrics stay).
- A metric whose source value is missing, a `bool`, or not a number is skipped. Order: by `entity_id`, then `name`.
- Sample `get__api_events_summary.json`: four rows, each with `camera`, `label`, `day`, `count`, `zones` `[]`: `front_door` `person` `2026-12-01` 2; `front_door` `person` `2026-12-02` 1; `front_door` `car` `2026-12-02` 1; `back_yard` `person` `2026-12-02` 2 (so `events_retained` is 4 and 2).

## 7. Docs (af-1032)
- `adapters/frigate/README.md`: what the adapter reads (section 4 table in short), the Frigate user (`aurafarm`, role `viewer`), the secret file names `frigate__<instance>__username` / `frigate__<instance>__password`, the two TLS set-ups and the `instances.yaml` example of section 1, why port 5000 (unauthenticated) and `http://` are refused, the one POST (login) and why, and the recording steps (section 5) as PowerShell on the PC from the repo root: `$env:PYTHONPATH = "sdk/src"` and `$env:AF_COOKIE = "frigate_token=<jwt>"` (the cookie value from a logged-in browser session of the `aurafarm` user; the secret only ever in `AF_COOKIE`, never on the command line) set first, then `python -m aurafarm_sdk.record --base-url https://<frigate host>:8971 --header-env Cookie=AF_COOKIE --paths-file adapters/frigate/fixtures/record-paths.txt --out adapters/frigate/fixtures/http/<instance> --redact-key go2rtc --redact-key ffmpeg --redact-key mqtt --redact-key onvif` (plus `--ca-bundle <pem>` with a private certificate), then copy `post__api_login.json` from `sample` into the new folder, then `Remove-Item Env:AF_COOKIE` and log the browser session out; recorded fixtures are reviewed by the owner before commit (lab names and addresses).
- `adapters/frigate/fixtures/record-paths.txt`: `/api/stats`, `/api/config`, `/api/events/summary`, one per line, with a `#` comment line on top.
- `docs/architecture/overview.md`: the `adapters/<id>/` row also names `frigate` (Frigate NVR, read-only, login session), and the Decisions line ends with `docs/decisions/frigate-login-post.md` (appended after the names already there, e.g. `docs/decisions/proxmox-rest-adapter.md` from af-1021); nothing else in it changes.
- Hub wiring test `adapters/frigate/tests/test_frigate_hub.py`: a `Registry` built from `Settings(inventory_dir=<tmp>, adapters_dir=<repo>/adapters, secrets_dir=<tmp secrets>)` with an `instances.yaml` holding the `frigate` instance `nvr` (`base_url` `https://frigate.example.invalid:8971`) and secret files `frigate__nvr__username` / `frigate__nvr__password` (fake values) loads it. The test then sets the object's `_transport` to an `httpx.MockTransport` (allowed because the client is made lazily), calls `health()` and asserts the login request's JSON carries the two file values. The env vars `AURAFARM_SECRET_FRIGATE__NVR__USERNAME`, `AURAFARM_SECRET_FRIGATE__NVR__PASSWORD`, `AURAFARM_SECRET_USERNAME` and `AURAFARM_SECRET_PASSWORD` are removed with `monkeypatch.delenv(name, raising=False)` first (the env provider is read before files).

## 8. Frigate API facts used (verify against the owner's Frigate)
- Port 8971 is the authenticated port (TLS on by default, self-signed unless configured); port 5000 is unauthenticated and internal. Auth exists from 0.14; user roles (`admin`, `viewer`) from 0.16 (**verify** the version).
- `POST /api/login`, JSON body `{"user": ..., "password": ...}` -> 200 and `Set-Cookie: frigate_token=<JWT>` (cookie name from `auth.cookie_name`); bad credentials -> 401 (**verify** the body and whether 400 is used); too many failed logins -> 429. Frigate also accepts `Authorization: Bearer <JWT>` (**verify**); the adapter uses the cookie. An expired or missing session on an `/api/` path is taken to answer 401 (**verify**: if Frigate's proxy answers a 302 redirect to `/login` instead, the adapter reports `degraded` `HTTP 302` and does not re-login; a later order would map it).
- `GET /api/version` returns plain text, not JSON (**verify**), so the version is read from `/api/stats` `service.version`.
- `GET /api/stats`: `cameras.<name>.{camera_fps, process_fps, detection_fps, skipped_fps}`, `detectors.<name>.inference_speed` (ms), `service.{version, latest_version, uptime, storage.<mount>.{total, used, free, mount_type}}` with sizes in MiB (**verify** units and whether disabled cameras appear).
- `GET /api/config`: the running config as JSON; Frigate replaces camera stream credentials with `*:*` and drops the MQTT password (**verify**; the stream-credential guard catches a leak either way).
- `GET /api/events/summary`: list of `{camera, label, sub_label, day, zones, count, has_clip, has_snapshot}` rows (**verify**).
