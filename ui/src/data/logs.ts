// Log lines from the hub (docs/architecture/logs-spec.md section 7). Admins only.

import { getJson } from '../api/client'

/** Worst first. A filter means "this and worse". */
export const SEVERITIES = ['critical', 'error', 'warning', 'info', 'debug'] as const

export type LogSeverity = (typeof SEVERITIES)[number]

export type LogSource = 'hub' | 'syslog-udp' | 'syslog-tcp' | 'demo'

/** What a line and a group of similar lines have in common. */
interface LogBase {
  source: LogSource
  /** Inventory host id; null when the hub is not sure. */
  host: string | null
  /** Inventory service id; null when the hub is not sure. */
  service: string | null
  /** The program that wrote the line. */
  app: string | null
  severity: LogSeverity
  text: string
}

export interface LogLine extends LogBase {
  id: number
  received_at: string
  /** The time in the line; without an offset the sender did not say its time zone. */
  claimed_at: string | null
  sender: string | null
  claimed_host: string | null
}

export interface LogGroup extends LogBase {
  count: number
  first_at: string
  last_at: string
}

/** `GET /api/logs` */
export interface LogPage {
  lines: LogLine[]
  /** Where the next page begins; null on the last one. */
  next: string | null
}

/** `GET /api/logs/groups` */
export interface LogGroups {
  groups: LogGroup[]
  more: boolean
}

interface Named {
  id: string
  name: string
}

/** `GET /api/logs/status` */
export interface LogStatus {
  receiver: { state: 'off' | 'on' | 'failed'; listen: string | null; error: string | null }
  counts: {
    received: number
    refused: number
    dropped: number
    cut: number
    stored: number
    waiting: number
  }
  last_refused: string | null
  since: string
  kept: { lines: number; max_lines: number; max_days: number; oldest_at: string | null }
  hosts: Named[]
  services: Named[]
}

/** Lines, newest first. */
export function getLogs(query: URLSearchParams, signal: AbortSignal): Promise<LogPage> {
  return getJson<LogPage>(`/api/logs?${query}`, signal)
}

/** Groups of similar lines, largest first. */
export function getLogGroups(query: URLSearchParams, signal: AbortSignal): Promise<LogGroups> {
  return getJson<LogGroups>(`/api/logs/groups?${query}`, signal)
}

/** The receiver, the counters and the names to filter by. */
export function getLogStatus(signal: AbortSignal): Promise<LogStatus> {
  return getJson<LogStatus>('/api/logs/status', signal)
}
