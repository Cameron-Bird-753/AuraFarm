import type { CheckKind, CheckResult } from '../data/types'

/** Kinds the hub cannot run: they need raw sockets or a subprocess. */
export const NOT_BUILT: readonly CheckKind[] = ['ping', 'traceroute']

export const CHECK_BUTTONS: readonly { kind: CheckKind; label: string }[] = [
  { kind: 'ping', label: 'Ping' },
  { kind: 'dns', label: 'DNS lookup' },
  { kind: 'port', label: 'Port' },
  { kind: 'http', label: 'HTTP' },
  { kind: 'tls', label: 'TLS' },
  { kind: 'traceroute', label: 'Traceroute' },
]

export function checkLabel(kind: CheckKind): string {
  return CHECK_BUTTONS.find((button) => button.kind === kind)?.label ?? kind
}

/** One card of the timeline. */
export interface TimelineEntry {
  id: number
  kind: CheckKind
  /** Inventory service id. */
  service: string
  /** Port chosen for a Port check, else undefined. */
  port: number | undefined
  /** What the card shows: the service name, with the port if one was chosen. */
  target: string
  /** Wall-clock time the check started (ISO). */
  startedAt: string
  /** Null while the check is still running. */
  result: CheckResult | null
}

/** The plain-text line the Copy button puts on the clipboard. */
export function copyLine(entry: TimelineEntry): string {
  const when = entry.startedAt
  if (entry.result === null) {
    return `${when} ${checkLabel(entry.kind)} ${entry.target}: running`
  }
  const { outcome, detail, durationMs } = entry.result
  return `${when} ${checkLabel(entry.kind)} ${entry.target}: ${outcome} (${durationMs} ms) ${detail}`
}
