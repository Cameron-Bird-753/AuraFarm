# Hub store spec (battle af-m3-store)

Shared names for orders af-1009 to af-1011. Each order reads only the sections it names. Background: `docs/decisions/sqlite-first.md`; the code these orders build on is described in `docs/architecture/hub-foundation-spec.md` sections 1, 5 and 6 (merged).

## 0. Rules for every order
- The rules of `docs/architecture/hub-foundation-spec.md` section 0 apply (Python 3.12, type hints, pydantic v2, `pathlib`, UTC times, no new dependencies, no network in tests, `ruff check .`, `ruff format --check .`, `python -m pytest -q`).
- Storage is stdlib `sqlite3` only: no ORM, no new package. Every SQL statement uses `?` parameters; never build SQL with f-strings or `%` from data.
- Tests use `tmp_path` or `":memory:"`; no test writes into the repository (in particular not into `<repo>/data/`).
- Health `detail` text is redacted with `Registry.redact` before it is stored, exactly as the API does before it is sent.
- Data from adapters (names, attributes) is untrusted text: stored and returned as plain values, never executed or used in SQL text.

## 1. Store and migrations (af-1009)
Package `hub/src/aurafarm_hub/store/`:
- `migrations/0001_initial.sql` (and later `000N_<name>.sql`): plain SQL files, applied in number order. 0001 creates the tables in section 4.
- `store.py`: `class Store` with `Store.open(path: Path | str) -> Store` (`":memory:"` allowed; for a file path the parent folder is created with `mkdir(parents=True, exist_ok=True)`), `close()`, and `schema_version() -> int`. Opening applies every migration whose number is above the stored version, each in one transaction, and records it in table `schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)`. Opening twice applies nothing new. A migration file whose name does not match `^\d{4}_[a-z0-9_]+\.sql$` raises `StoreError` naming the file. Connection settings: `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` for file databases.
- Migration recipe (stdlib `executescript()` commits an open transaction first, so do not use it for migrations): connect with `isolation_level=None` (autocommit), set the pragmas before any transaction, then for each pending migration run `BEGIN`, execute the file's statements one at a time (split the file into statements with `sqlite3.complete_statement`), insert its `schema_migrations` row with `?` parameters, and `COMMIT` (`ROLLBACK` and raise `StoreError` naming the file on failure).
- Migration files are found with `importlib.resources.files("aurafarm_hub.store") / "migrations"` (a `migrations/__init__.py` is not needed when using `files()` on the parent package).
- `Store` methods are synchronous; the API calls them directly (SQLite calls are short; no thread pool needed now). One `sqlite3.Connection` per `Store`, `check_same_thread=False`, guarded by a `threading.Lock`.

Config (`aurafarm_hub.config.Settings`, env name in brackets):
| Field | Env | Default |
|---|---|---|
| `db_path` | `AURAFARM_DB` | `<data_dir>/aurafarm.db` (derived like `secrets_dir`) |
| `poll_seconds` | `AURAFARM_POLL_SECONDS` | `60` (int, `0` = no background polling, `>= 0`) |

App lifecycle (`create_app`): a FastAPI `lifespan` opens the store at startup (`app.state.store`), starts the poller (section 2) and on shutdown, or when start-up fails half-way, stops the poller, calls `Registry.aclose()` and closes the store. `Registry.aclose()` calls `aclose()` of every adapter that has one, at the same time and within 2 seconds together; one that raises or hangs is logged by its key and does not stop the others. Before startup or without lifespan (a `TestClient` used without `with`) `app.state.store` is `None`. `create_app` itself writes nothing to disk (it still reads the inventory and adapters as today). Existing tests that use `with TestClient(...)` must give the app a `tmp_path` `data_dir` or `AURAFARM_DB` (e.g. `hub/tests/test_secrets.py:178`).

## 2. Health history and poller (af-1010)
- `Registry` gets an optional store: `Registry(settings, *, store: Store | None = None, ...)` or `registry.attach_store(store)` (the order picks one; the lifespan attaches the store it opened). After every fresh check (not a cache hit) the registry calls `store.record_health(key, health)` with `detail` already redacted. `Registry.health(key, *, refresh: bool = False)`: `refresh=True` skips the cache (the poller uses it, so a `poll_seconds` below `max_age` still checks). At shutdown the lifespan detaches the store from the registry before closing it.
- `Store.record_health(instance_key: str, health: Health) -> bool` (whether it added an event): upserts `health_latest` (one row per instance) and inserts into `health_events` only when `status` or `reason` differs from the last event of that instance (first check always inserts). After an insert, keep at most `HISTORY_LIMIT = 500` events per instance (delete the oldest).
- `Store.health_history(instance_key: str, limit: int) -> list[HealthEvent]` newest first; `Store.latest_health(instance_key) -> Health | None`.
- Poller (`aurafarm_hub/poller.py`): `Poller(registry, interval: float)` with `start()` / `stop()`; an asyncio task that every `interval` seconds (the lifespan passes `poll_seconds`) calls `registry.health(key, refresh=True)` for every instance key, then `registry.sample_metrics(key)`, up to 4 instances at the same time, so a hanging service does not hold up the others; the next round starts `interval` seconds after every instance is done, so an instance is never polled twice at once; an exception for one instance is logged (redacted) and the loop goes on; `stop()` cancels it and waits. `poll_seconds == 0`: no task.
- `GET /api/services/{id}/history?limit=50` (`limit` 1..500, default 50; outside the range is 422): the events of the service's `entity` when its adapter can tell its state from the instance's (a guest, a camera, a Home Assistant entity; the poller records them under the entity id for what the inventory names), else of the instance that owns it, newest first: `{"service": "<id>", "instance": "<adapter>:<instance>" | null, "events": [{"status", "reason", "detail", "checked_at"}]}`. Unknown service: 404 (as `GET /api/services/{id}`). Service without entity: `instance: null`, `events: []`. Store not open: 503 with `detail` `"store not open"`.

## 3. Discovery proposals (af-1011)
- `Registry.discover(key) -> list[Entity]`: calls `adapter.discover()` with the hub-side timeout (same as health). Only instances whose manifest lists the `discover` capability are asked; the registry keeps the manifest per instance for this.
- `Store.save_entities(instance_key, entities, seen_at)`: upserts table `entities` (section 4); `first_seen` is kept from the first time, `last_seen` updated; `attributes` stored as JSON text (`json.dumps(..., sort_keys=True)`).
- `GET /api/discovery`: asks every discover-capable instance (up to 4 at the same time; a failure is named by its error code: `timeout` after the hub-side limit, `<code>: <detail>` for an `AdapterHttpError`, e.g. `auth_failed: HTTP 401`, `auth_failed: <exception class>` for a secret that is missing, unreadable or not allowed (`SecretMissingError`, `SecretUnreadableError`, `PermissionError`), `unreachable: <exception class>` for anything else, an adapter's own `KeyError` included; `Registry.metrics()` uses the same codes), saves the entities when the store is open, and returns proposals, never changing YAML:
  - `new`: entities an adapter reported whose `id` is not the `entity` of any inventory host or service: `{"id", "kind", "name", "instance"}`, sorted by `id`.
  - `missing`: inventory hosts and services whose `entity` belongs to an instance that answered but did not report that id: `{"item": "host:<id>" | "service:<id>", "entity"}`, sorted by `item`.
  - `matched`: count of inventory entities that were reported.
  - `errors`: `{"instance", "reason"}` for instances that failed (their inventory items are not listed as missing), sorted by `instance`. An inventory entity whose `<adapter>:<instance>` is not configured in `instances.yaml` is in neither `missing` nor `errors`.
  - `checked_at`: UTC time of the oldest answer used.
  - Answers are shared: what an instance reported is used again for 5 minutes, a failure for 30 seconds, and requests at the same time wait for one question (`Registry.discovered`). `?fresh=true` (the page's "Run again") asks again unless the answer is under 5 seconds old. Entities are saved once per answer.
- With the demo inventory and adapter, `missing` is empty and `new` holds the demo entities no inventory item points to (for example storage entities).

## 4. Tables (migration 0001)
```sql
CREATE TABLE health_latest (
  instance TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  reason TEXT,
  detail TEXT,
  checked_at TEXT NOT NULL
);
CREATE TABLE health_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  instance TEXT NOT NULL,
  status TEXT NOT NULL,
  reason TEXT,
  detail TEXT,
  checked_at TEXT NOT NULL
);
CREATE INDEX health_events_instance ON health_events (instance, id);
CREATE TABLE entities (
  id TEXT PRIMARY KEY,
  instance TEXT NOT NULL,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  attributes TEXT NOT NULL,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL
);
```
Times are ISO 8601 UTC strings (`datetime.isoformat()`). `schema_migrations` (section 1) is created by the store itself before migrations run.
