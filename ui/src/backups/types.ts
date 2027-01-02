// `GET /api/backups` and `GET /api/changes` (docs/architecture/backups-spec.md).

export type BackupState = 'fine' | 'old' | 'failed' | 'never' | 'unknown'

export interface ServiceRef {
  id: string
  name: string
}

/** Something a service did not let the hub read. */
export interface Gap {
  instance: string
  area: 'guests' | 'jobs' | 'tasks' | 'logs' | 'files' | 'rights'
  where: string | null
  /** `not_allowed`, `too_many`, `unexpected_format`, `not_listed`, `no_task` or an adapter error code. */
  reason: string
}

export interface ReadError {
  instance: string
  reason: string
}

export interface GuestBackup {
  id: string
  name: string
  kind: string
  node: string
  instance: string
  template: boolean
  services: ServiceRef[]
  job: 'yes' | 'none' | 'disabled' | 'unknown'
  state: BackupState
  last_good: { at: string; size_bytes: number | null } | null
  last_failed: { at: string; reason: string | null } | null
  history_from: string | null
}

export interface Backups {
  max_age_days: number
  checked_at: string
  guests: GuestBackup[]
  jobs: {
    instance: string
    id: string
    enabled: boolean
    schedule: string | null
    storage: string | null
    next_run: string | null
    covers: string
  }[]
  job_failures: { instance: string; node: string; at: string; reason: string | null }[]
  storages: {
    instance: string
    name: string
    node: string
    used_bytes: number | null
    total_bytes: number | null
  }[]
  gaps: Gap[]
  errors: ReadError[]
}

export type ChangeResult = 'ok' | 'warning' | 'failed' | 'running' | 'unknown'

export interface GuestRef {
  /** Null for a guest that no longer exists. */
  id: string | null
  name: string
}

export interface ChangeRun {
  guest: GuestRef
  services: ServiceRef[]
  started_at: string
  ended_at: string | null
  result: ChangeResult
  detail: string | null
}

export interface Change {
  id: string
  instance: string
  node: string
  kind: string
  task: string
  guest: GuestRef | null
  services: ServiceRef[]
  started_at: string
  ended_at: string | null
  result: ChangeResult
  detail: string | null
  /** What a backup job did to each guest. */
  runs: ChangeRun[]
}

export interface Changes {
  changes: Change[]
  total: number
  history: { instance: string; from: string | null }[]
  gaps: Gap[]
  errors: ReadError[]
}
