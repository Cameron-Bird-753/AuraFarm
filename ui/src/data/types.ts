// Types for the features the hub cannot serve yet. Sample data (ui/src/sample/)
// and the future hub endpoints both produce these shapes.

/** The mode `useHubMode` reports; the data functions take it as an argument. */
export type HubMode = 'demo' | 'live'

/** Where a result came from: the hub, sample data, or nowhere (live, no endpoint yet). */
export type DataSource = 'hub' | 'sample' | 'none'

export interface DataResult<T> {
  source: DataSource
  data: T
}

export interface HostResources {
  /** Inventory host id, or the node name when the inventory has no such host. */
  id: string
  name: string
  /** Adapter instance that reported the host. */
  instance: string
  cpuPct: number
  ramUsedBytes: number | null
  ramTotalBytes: number | null
  /** Up to 24 CPU samples, oldest first, percent. */
  cpuHistory: number[]
}

export interface StoragePool {
  id: string
  name: string
  host: string
  usedBytes: number
  totalBytes: number
}

export interface WanStatus {
  status: 'up' | 'down'
  inMbps: number
  outMbps: number
  /** 24 samples of inbound throughput, oldest first. */
  inHistory: number[]
}

export interface Resources {
  hosts: HostResources[]
  pools: StoragePool[]
  /** Null until an OPNsense adapter exists. */
  wan: WanStatus | null
  /** Instances that could not be read. */
  errors: { instance: string; reason: string }[]
}

export type CheckKind = 'ping' | 'dns' | 'port' | 'http' | 'tls' | 'traceroute'

export type CheckOutcome = 'pass' | 'fail' | 'warn'

export interface CheckResult {
  kind: CheckKind
  /** Inventory service id. */
  service: string
  /** The port looked at; null for a DNS check. */
  port: number | null
  outcome: CheckOutcome
  /** Short detail text. */
  detail: string
  durationMs: number
}

export type LogSeverity = 'debug' | 'info' | 'warning' | 'error'

export interface LogLine {
  id: string
  /** ISO timestamp. */
  time: string
  severity: LogSeverity
  /** Inventory service id. */
  service: string
  /** Inventory host id. */
  host: string
  source: string
  message: string
}

export interface Runbook {
  id: string
  title: string
  summary: string
}

/** The fields of a case the user edits (`POST` and `PATCH /api/cases`). */
export interface CaseFields {
  title: string
  /** Inventory service id. */
  service: string
  status: 'open' | 'resolved'
  symptoms: string
  root_cause: string
  resolution: string
  /** Lines describing the checks linked to the case. */
  checks: string[]
}

/** A case as the hub returns it. */
export interface CaseRecord extends CaseFields {
  id: number
  /** ISO timestamp. */
  opened_at: string
  resolved_at: string | null
}

export interface CaseQuery {
  text: string
  status: '' | 'open' | 'resolved'
}

export interface UserRecord {
  id: string
  name: string
  /** A role name from the role matrix. */
  role: string
}

export interface StatusTile {
  /** Inventory service id of a service marked public. */
  serviceId: string
  /** Public label, never a hostname or address. */
  label: string
}

export interface ChatMessage {
  from: 'user' | 'assistant'
  text: string
}
