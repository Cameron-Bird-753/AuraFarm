# Keep the first logs in the hub's SQLite database

- Status: proposed
- Date: 2027-01-01 (proposed)

## Context
The Logs page needs a real feed. The roadmap (Phase 3) names VictoriaLogs as the lead candidate for a log store, filled by
collectors such as Vector. That means at least two more programs to install, update, secure and back up, before the first
line shows. Today one person looks at a handful of machines.

Options:
1. VictoriaLogs or Loki now. Right for a lot of data, too much for a first feed.
2. A table in the hub's SQLite database, filled by a small syslog receiver in the hub.
3. Only sample data until Phase 3.

## Decision
Option 2. Lines are kept in the table `logs` of the hub's database, with hard limits on size, rate and age
(`docs/architecture/logs-spec.md`). The receiver is off until an address is set. No full-text index (FTS5): with at most
1,000,000 rows a plain search is fast enough, and an index would roughly double the writing.

The API (`/api/logs`) says nothing about SQLite, so another store can take its place behind the same page.

## Consequences
- Works at once, in demo mode and in tests too, with nothing to install.
- Lines are lost while the hub is down or restarts: there is no buffer on the sender's side. That is acceptable for looking
  around, not for an audit trail.
- Logs and the hub's users, sessions and cases share one file. The limits keep the log part small, and it has its own
  connections, but a backup of the database now holds log lines too.
- UDP senders can be forged, so lines are hints and never trigger anything.

## When to move on
Any one of these is a reason to install VictoriaLogs and make the hub read from it:
- the page shows dropped lines in normal use, not only during a fault (more than 1,000 lines a second);
- more than 1,000,000 lines, or more than a year, have to be kept;
- searches over the whole range often take more than 3 seconds;
- lines must survive a restart of the hub, or must prove something;
- sources that need a collector: files, journald, Docker.

The syslog receiver can then go, because the collector does that job. The rows need not be moved: they age out.
