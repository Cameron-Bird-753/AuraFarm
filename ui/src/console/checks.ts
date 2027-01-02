import type { ServiceSummary } from '../api/types'
import type { CheckKind, CheckResult } from '../data/types'

/** Ports that speak TLS, as in `hub/src/aurafarm_hub/checks.py`. */
const HTTPS_PORTS: readonly number[] = [443, 8006, 8443, 8971]

/** Whether the inventory has what a check of `kind` needs for `service`. */
export function canRun(kind: CheckKind, service: Pick<ServiceSummary, 'url' | 'ports'>): boolean {
  const scheme = /^(https?):\/\//i.exec(service.url ?? '')?.[1].toLowerCase()
  switch (kind) {
    case 'ping':
    case 'traceroute':
      return false
    case 'dns':
      return true
    case 'port':
      return service.ports.length > 0
    case 'http':
      return scheme !== undefined || service.ports.length > 0
    case 'tls':
      // A service with a plain http address has no certificate, whatever its port.
      return scheme === undefined
        ? service.ports.some((port) => HTTPS_PORTS.includes(port))
        : scheme === 'https'
  }
}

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
