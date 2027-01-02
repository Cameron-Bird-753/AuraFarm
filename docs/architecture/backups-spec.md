# Backups and changes

Two read-only pages from what a service already knows: Backups (per VM and container) and Changes (the task list as a timeline). Source today: Proxmox VE, through the read-only token of `adapter-proxmox-spec.md`. Roadmap: "Change safety" (backup dashboard) and the change timeline.

## 1. Rules
- GET only. Nothing is started, stopped or changed, and nothing is stored by the hub (no migration).
- **An empty answer is not a fact.** Proxmox leaves out what a token may not see, without an error. Every part that could not be read becomes a *gap*, and what depends on it is "not known".
- "Good" means that Proxmox finished the backup without an error. No page says that a backup can be restored: nothing tests that.
- Text from Proxmox (names, results, log lines) is untrusted: one line, at most 200 characters, redacted, shown as plain text.

## 2. What the adapter reads, and the right each path needs
Checked on 2027-01-01 in the published Proxmox source (`pve-manager`: `API2/Tasks.pm`, `API2/Backup.pm`, `API2/Cluster/BackupInfo.pm`, `API2/Cluster.pm`, `VZDump.pm`; `pve-storage`: `API2/Storage/Content.pm`, `Storage.pm`; `pve-access-control`: `AccessControl.pm`, `RPCEnvironment.pm`). That is the current branch, not the 8.4.1 tag. `PVEAuditor` holds every `*.Audit` right and no other.

| Path below `/api2/json` | Needs | `PVEAuditor` on `/` | Without it |
|---|---|---|---|
| `cluster/resources` | `VM.Audit`, `Datastore.Audit`, per item | yes | items are left out |
| `access/permissions` | nothing (own rights) | yes | - |
| `cluster/backup` | `Sys.Audit` on `/` | yes | 403 |
| `cluster/backup-info/not-backed-up` | `Sys.Audit` on `/`, `VM.Audit` per guest | yes | 403 |
| `nodes/<node>/tasks` | `Sys.Audit` on `/nodes/<node>` | yes | **only the token's own tasks, no error** |
| `nodes/<node>/tasks/<upid>/log` | `Sys.Audit` on `/nodes/<node>` | yes | 403 |
| `nodes/<node>/storage/<storage>/content?content=backup` | `Datastore.Audit` to ask; each file `Datastore.AllocateSpace` on the storage and `VM.Backup` on the guest (or `Datastore.Allocate`) | **no** | **an empty list, no error** |

So:
- The token's own rights are read first. Without `Sys.Audit` on a node (or when the node comes without its numbers) its task list proves nothing.
- Backup files are asked for only where the rights allow it. With `PVEAuditor` they do not, and the page uses the backup tasks and their logs instead. The owner does not have to widen the token. The cost: a file that was deleted or pruned later still counts as the last good backup, and the size is not known for Proxmox Backup Server (its logs do not have that line).
- Where files can be listed, they win: a good task no longer counts when its file is gone from the storage its log names. If that storage was not in the list, the task counts and the gap is `not_listed`.
- A file counts only with a task here that made it, and when its type (VM or container) fits. Two hosts can share a storage and both have a guest 100: a file without a task is the gap `no_task`, and the guest is "Not known" unless it has a good backup of its own.
- A file that Proxmox Backup Server could not verify (`verification.state` is `failed`) is a failed backup. Only a token that may list files shows this.
- A number can be used again. Runs and files from before the newest `destroy`, `create` or `restore` task of that number are ignored. A change older than the newest 300 tasks of a node is not noticed.
- Limit: a role `NoAccess` set on one node, storage or guest below `/` is not in the answer of `access/permissions`. For a node the missing numbers show it; for a storage or guest it is not noticed.

`_PATHS` in `adapter.py` is the allow-list: any other path is refused before it is sent. Names inside a path are matched too.

## 3. `activity()` (capability `activity`)
Models: `aurafarm_sdk/activity.py`. One reading returns guests with their newest good and newest failed backup, jobs, storages that take backups, changes and gaps. Only a failing `cluster/resources` fails the whole reading.
- Tasks: the newest 300 per node, and the newest 200 of type `vzdump`, so that other tasks do not push backups out.
- A `vzdump` task can cover many guests and ends with `job errors` when one of them fails. Its log says what happened to each one, with the reason and the archive size. Log times are the node's local time without a zone, so only the differences between them are used, added to the start of the task.
- A log that is empty, cut off, worded differently, or silent about a guest it names is the gap `unexpected_format`. The guests it leaves open are "Not known" unless something newer shows a good backup; when the log does not say which guests the job covers, that is every guest. A task for a single guest still counts by its own result.
- A finished log never changes: it is read once and kept in memory. At most 40 logs are read per reading, newest first; the rest follow in the next one and are a gap until then.
- Job cover: computed from the jobs, because Proxmox's own `not-backed-up` list counts jobs that are turned off. `yes`, `none`, `disabled` or `unknown`.
- Screens being opened (`vncproxy`, ...) are left out of the changes.

Requests per reading and instance: 5, plus 2 per node, plus new logs, plus 1 per storage whose files may be seen. At most 4 at the same time.

## 4. Cache
`aurafarm_hub/activity.py` keeps each instance's answer, failures included, for 60 seconds. Callers that overlap wait for the same reading, and both pages share it, so more tabs do not mean more requests. Nothing is read while no page asks; the health poller does not use it. A reading may take 18 seconds.

## 5. `GET /api/backups`
`{max_age_days, checked_at, guests, jobs, job_failures, storages, gaps, errors}`. A guest:

```json
{"id": "proxmox:sample:lxc/101", "name": "dns-1", "kind": "lxc", "node": "pve-sample", "instance": "proxmox:sample",
 "template": false, "services": [{"id": "dns", "name": "DNS"}], "job": "yes", "state": "failed",
 "last_good": {"at": "2026-12-30T02:07:48Z", "size_bytes": 641728512},
 "last_failed": {"at": "2026-12-31T02:09:00Z", "reason": "unable to create archive: No space left on device"},
 "history_from": "2026-10-30T07:00:00Z"}
```

| State | Shown as | When |
|---|---|---|
| `failed` | Failed | the newest finished attempt failed |
| `fine` | Fine | the last good backup is not older than the limit |
| `old` | Old | it is older, and nothing newer went unread |
| `never` | None found | none in a history that was read completely and goes back further than the limit, or none among the files either |
| `unknown` | Not known | everything else, such as a backup time more than 5 minutes in the future, or a first backup that is running |

- The limit is `AURAFARM_BACKUP_MAX_AGE_DAYS` (default 8: a weekly job plus a day; 0.5 to 366). With daily jobs 2 fits better.
- `services`: the services whose `entity` is the guest, and those on an inventory host whose `entity` is the guest.
- `job_failures`: a backup job that is the newest on its node, failed and named no guest, for example because the storage was offline.
- `gaps`: `{instance, area, where, reason}`; `area` is `guests`, `jobs`, `tasks`, `logs`, `files` or `rights`, `reason` is `not_allowed`, `too_many`, `unexpected_format`, `not_listed`, `no_task` or an error code.
- `errors`: instances that gave nothing, with an error code.

## 6. `GET /api/changes`
`{changes, total, history, gaps, errors}`: the newest 500 tasks of all instances, newest first. `kind` is `start`, `stop`, `restart`, `migrate`, `snapshot`, `backup`, `restore`, `create`, `delete`, `change` or `other`; `task` is Proxmox's own name; `result` is `ok`, `warning`, `failed`, `running` or `unknown`. `runs` holds what a backup job did to each guest. `history` says from when on the list has no holes. The Proxmox user who started a task is not sent.

Both endpoints are open to viewers, like resources and discovery.

## 7. Pages
- `#/backups`: what needs care first, then what could not be read, the jobs and the storages.
- `#/changes` and `#/changes/<guest id>`: by day in the browser's time zone, with filters for guest, kind and failures. For one guest a backup job shows what it did to that guest.

## 8. Test data
- `adapters/proxmox/fixtures/http/sample`: a good, a failed, an old and a missing backup, and a job that is turned off. `restricted`: a token without `Sys.Audit` (403 on the jobs, an empty task list).
- A fixture may have a `clock` (seconds since 1970): mocklab moves its times to now when it starts. Tests that replay a fixture see the times as written.
- The demo adapter's fixtures have the same states with `<field>_hours_ago`.

## 9. Not built
Alerts for missed backups, the 3-2-1 check, restore tests, Proxmox Backup Server as its own adapter, and changes from other services.
