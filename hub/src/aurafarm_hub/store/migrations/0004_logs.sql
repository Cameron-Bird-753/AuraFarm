CREATE TABLE logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  received_ms INTEGER NOT NULL,
  claimed_at TEXT,
  source TEXT NOT NULL,
  sender TEXT,
  claimed_host TEXT,
  host TEXT,
  service TEXT,
  app TEXT,
  severity INTEGER NOT NULL CHECK (severity BETWEEN 0 AND 4),
  text TEXT NOT NULL,
  pattern INTEGER NOT NULL
);

CREATE INDEX logs_received ON logs (received_ms, id);

CREATE INDEX logs_pattern ON logs (pattern, received_ms);
