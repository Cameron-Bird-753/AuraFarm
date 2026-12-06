# Store: SQLite first

- Status: accepted (owner, 2026-12-06)
- Date: 2026-12-06

## Context
The hub keeps cached state, history, cases and the audit log. The roadmap left SQLite vs Postgres open.

## Decision
- Start with SQLite through Python's standard `sqlite3` module, one file under the hub's data folder.
- Versioned schema migrations from the first table, so a later move to Postgres is a new storage backend behind the same interface.
- No ORM for now.
- Tests use an in-memory or temporary database.

## Consequences
- Nothing extra to run in tests, CI, demo mode or a first install.
- Full-text search uses SQLite FTS5 first; vector search stays on the research list.
- Postgres support becomes its own decision when multi-user load or the compose install needs it.
