import type { CheckKind, CheckResult } from '../data/types'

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
  target: string
  /** Wall-clock time the check started (ISO). */
  startedAt: string
  /** Null while the check is still running. */
  result: CheckResult | null
}

/** The port number in `text`, or null when it is not a whole number from 1 to 65535. */
export function parsePort(text: string): number | null {
  if (!/^\d{1,5}$/.test(text.trim())) {
    return null
  }
  const port = Number(text)
  return port >= 1 && port <= 65535 ? port : null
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
