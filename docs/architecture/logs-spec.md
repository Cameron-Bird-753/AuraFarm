# Logs: the first real feed

Status: built on branch `agent/claude/af-logs`. Decision: `docs/decisions/logs-in-sqlite.md`. Background: `roadmap.md` Phase 3,
`hub-store-spec.md`, `auth-spec.md`. No new packages: sockets, threads, `re` and `sqlite3` from the standard library.

A *line* is one log message. *Syslog* is the old, simple way in which routers, NAS boxes and Linux machines send their log lines
over the network.

## 1. Sources
| `source` | What | When |
|---|---|---|
| `hub` | the hub's own events (section 2) | live mode |
| `syslog-udp`, `syslog-tcp` | lines that devices send to the hub (section 3) | only with `AURAFARM_SYSLOG` |
| `demo` | made-up sample lines, and the hub's own events in demo mode | demo mode only |

The sample lines are written at every start in demo mode, dated backwards from that moment. Every start, in any mode, first
deletes the old ones, so a live hub never shows them, even with a database that was used for the demo.

## 2. The hub's own events
- **Service state:** when the health status or reason of an adapter instance changes (the rule of `health_events`), one line for
  each inventory service that the instance reports on, for example `Docs is down: timeout (checked by demo:pve2)`. An instance
  without services gets one line of its own. `down` is an error, `degraded` a warning, `up` is info.
- **Failed adapters:** when reading metrics or discovering entities starts to fail, fails with another code, or works again.
  The same failure every minute is one line, not one per minute.

They carry error codes and redacted details, never an exception message.

## 3. The syslog receiver
Off by default. Settings (all need a restart):

| Field | Env | Default | Meaning |
|---|---|---|---|
| `syslog` | `AURAFARM_SYSLOG` | none = off | address and port to listen on, UDP and TCP: `10.0.0.5:5514`, `0.0.0.0:5514`, `[::]:5514`. An address, not a name |
| `syslog_allow` | `AURAFARM_SYSLOG_ALLOW` | none | extra senders, comma separated: addresses or networks (`10.0.0.9, 10.0.20.0/24`), at most 64 |
| `log_days` | `AURAFARM_LOG_DAYS` | `14` | how long a line is kept (1 to 365) |
| `log_rows` | `AURAFARM_LOG_ROWS` | `200000` | how many lines are kept (1,000 to 1,000,000) |

- **Who may send:** the addresses of the inventory's hosts, and `AURAFARM_SYSLOG_ALLOW`. Anything else is refused before it is
  looked at, and counted; the page names the last refused address, which helps when a device was forgotten.
- **UDP senders can be forged.** A UDP packet carries any sender address that its sender likes to write. The list keeps out
  mistakes and noise, not an attacker on the network: whoever can reach the port can write lines in the name of any listed host.
  So a line is a hint, never proof, and nothing in the hub acts on one. TCP is harder to forge, because the sender has to
  answer at its address. Neither is encrypted. Let the firewall open the port to the log senders only.
- A port below 1024 (syslog's usual 514) needs extra rights on Linux. Use 5514 and set that port on the device.
- When the address cannot be used, the hub starts without the receiver, logs a warning, and the page says why.
- **Formats:** RFC 5424 and RFC 3164 ("BSD"), 3164 also with an ISO time. Anything else is kept as plain text at level `info`.
  RFC 5424 *structured data* is dropped when the line has a message, else it is the text. TCP takes one line per newline, or
  the length in front (RFC 6587). At most 32 TCP connections; a new one replaces the one that was silent longest.

## 4. What a line holds
Migration `0004_logs.sql`, table `logs`; API names in brackets where they differ.

| Column | Meaning |
|---|---|
| `id` | counts up |
| `received_ms` (`received_at`) | when the hub got it, in UTC milliseconds. Sorting, filters and deleting use only this time |
| `claimed_at` | the time in the line itself, as ISO text in UTC, whole seconds. Without a UTC offset the sender did not say its time zone (RFC 3164 never does; its missing year is the one nearest to now) |
| `source` | section 1 |
| `sender` | the address it came from; empty for the hub's own lines |
| `claimed_host` | the host name in the line |
| `host` | inventory host: the one with the sender's address. Several hosts on one address: the one the line names. A sender that only the allow list names may be a relay, so its lines belong to the inventory host they name. Else empty |
| `service` | inventory service on that host whose `id`, `name` or `log_names` is the program name, without case. None or several: empty, the hub does not guess |
| `app` | the program name in the line (`sshd`) |
| `severity` | `critical` (syslog 0 to 2), `error` (3), `warning` (4), `info` (5, 6), `debug` (7); stored as 0 to 4 |
| `text` | the message: one line, without control characters, secrets hidden, at most 2,000 characters |
| `pattern` | a number that similar lines share (section 7) |

`log_names` is a new optional list of an inventory service, for programs that are not called like it:

```yaml
- id: firewall
  name: Firewall
  host: opnsense
  category: network
  log_names: [filterlog, unbound]
```

## 5. Cleaning, before anything is stored
1. Bytes are read as UTF-8; broken ones become `�`.
2. Terminal colour codes, control characters and invisible characters that change the reading direction are removed; a tab or
   newline becomes a space.
3. Secrets become `[redacted]`: every secret value the hub itself has read; the value after a name such as `password`, `token`,
   `secret`, `api_key`, `cookie` (with `=`, `:` or as `--password x`, also in JSON); `Authorization` headers and bearer tokens;
   user and password in a URL; `curl -u user:x`, `mysql -px`, `<password>x</password>`; JSON web tokens, private key blocks and the well-known token forms of GitHub, GitLab, Slack and AWS.
4. Longer text is cut and ends in `[cut]`. What was cut off is never stored. A word that the cut went through is dropped.

This hides the **obvious** cases. A password in a free sentence ("the new password is ...") stays. So the page is for admins only.

Every pattern runs in time proportional to the length of the line, so a hostile line cannot keep the hub busy.

## 6. Limits
| What | Limit | Beyond it |
|---|---|---|
| one line | 4,096 bytes received, 2,000 characters stored | cut, counted as `cut` |
| reading | 100 lines per 10 ms (10,000/s), refused and empty ones included; 512 bytes at a time from a TCP connection | UDP: the operating system drops them, and nobody can count those. TCP: the sender has to wait |
| waiting lines | 5,000; the hub's own events wait apart (1,000), so a flood cannot push them out | dropped, counted |
| writing | 100 lines per 0.1 s (1,000/s), one transaction | the rest waits |
| kept lines | `log_days` and `log_rows` | the oldest are deleted, at most 500 at a time |

**A flood must not slow the API.** One thread reads the sockets and one cleans and writes, both with the fixed rates above, so
their share of the processor is bounded. Lines are written and searched through database connections of their own, so they never
hold the lock that the login and every other route need. Measured: section 9.

A batch that the database refuses (locked, disk full) is counted as dropped and the next one is tried.

One very noisy device can fill the queue and the kept lines at the cost of the others. Limits per device are not built.

## 7. API
Admins only, enforced by the guard (`auth-spec.md` section 4): 401 without a session, 403 `admin only` for a viewer. The answers carry
`Cache-Control: no-store`.

`GET /api/logs`: newest first.

| Query | Meaning |
|---|---|
| `since`, `until` | ISO times with offset; `since` is included, `until` is not |
| `service` | inventory service id |
| `host` | inventory host id, or the sender's address |
| `severity` | this level and worse: `warning` also gives `error` and `critical` |
| `q` | up to 200 characters, looked for in the text and the program name, ignoring ASCII case. `%` and `_` are plain characters |
| `limit` | 1 to 200, default 100 |
| `before` | `next` of the previous answer |

```json
{"lines": [{"id": 7, "received_at": "2027-01-01T20:00:00.123Z", "claimed_at": "2027-01-01T20:00:00+00:00",
            "source": "syslog-udp", "sender": "10.10.10.1", "claimed_host": "fw", "host": "opnsense",
            "service": "firewall", "app": "filterlog", "severity": "info", "text": "..."}],
 "next": "1798833600123-7"}
```
`next` is `null` on the last page. A `before` that is not such a text is 422.

`GET /api/logs/groups`: the same filters without `limit` and `before`. Lines that differ only in numbers, addresses and ids are one
group: `{"groups": [{"count", "first_at", "last_at", "host", "service", "app", "severity", "source", "text"}], "more": bool}`, the 50 largest,
largest first. Everything but `count` and `first_at` is from the newest line of the group. `first_at` is the oldest line of the
group **still kept**, also when it is outside the filters, so "first seen a minute ago" means new.

`GET /api/logs/status`: what the page needs around the lines:
`receiver` (`state` `off`, `on` or `failed`, `listen`, `error`), `counts` since the hub started (`received`, `refused`, `dropped`, `cut`, `stored`,
`waiting`), `last_refused`, `since`, `kept` (`lines`, `max_lines`, `max_days`, `oldest_at`), and `hosts` and `services` of the inventory (`id`, `name`).

A search that takes longer than 3 seconds is stopped: 503 `{"detail": "the search took too long, choose a shorter time"}`.

## 8. UI (`ui/src/logs/`)
- Filters: time (last 15 minutes, hour, day, week, all, or from and to), service, host, severity, text. They are in the address
  (`#/logs?severity=warning&q=dhcp`), so a view can be kept or sent. The link in the menu clears them.
- Two views: **Lines** and **Similar lines** (the groups).
- Newest first, 100 at a time, **Load older** up to 1,000 lines. The list reads itself again every 10 seconds while the tab is
  visible. **Pause** stops that; loading older lines pauses too, so that the list does not move while somebody reads.
- Each line opens for the details: both times, sender, claimed name, program, source.
- States: receiver off (with how to switch it on), receiver failed, nothing yet, nothing matches (with **Clear filters**), failed (with
  **Retry**). A refresh that fails leaves the lines on the page and says so. Dropped and refused lines are shown with their number.
- Demo lines carry a `demo` mark and the top bar says `sample data`.
- A viewer has no Logs link; typed by hand the page says `Only an admin can do this` and asks the hub nothing.

## 9. Measured
On the owner's Windows PC, 2027-01-01, a demo hub with one client that asks five routes in turn, while three other processes sent
about 235,000 datagrams a second and as many TCP lines as the hub would take:

| Route | quiet, median / 99 % / worst | flood, median / 99 % / worst |
|---|---|---|
| `/api/health` | 1.6 / 2.7 / 13.5 ms | 1.4 / 6.9 / 10.2 ms |
| `/api/services` | 1.1 / 1.9 / 2.1 ms | 1.0 / 1.6 / 2.9 ms |
| `/api/cases` | 1.4 / 2.2 / 4.6 ms | 1.2 / 2.6 / 8.5 ms |
| `/api/logs` | 2.3 / 3.6 / 4.2 ms | 2.3 / 5.2 / 9.5 ms |

The hub read about 10,000 lines a second and stored about 900. Since then the limit also counts many small rounds; on that PC, whose
pauses are longer than asked for, it now reads about 6,400 a second. The table was not measured again. A slower machine was not measured.

Searching a full table, straight from the store: newest page 5 ms; a text that is nowhere 76 ms in 200,000 lines and 390 ms in 1,000,000;
groups of everything 0.5 s and 2.9 s, so with 1,000,000 lines that one can hit the 3-second limit. 200,000 lines take about 50 MB,
1,000,000 about 250 MB. The file does not shrink when lines are deleted; the space is used again.

## 10. Not built
Log files, journald, Docker and Home Assistant logs; parsing firewall lines into fields; alerts; limits per device; encrypted syslog (RFC
5425); export. Where to go from SQLite: `docs/decisions/logs-in-sqlite.md`.
