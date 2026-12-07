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
