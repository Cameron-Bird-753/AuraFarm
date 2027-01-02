import type { LogLine, LogSource } from '../data/logs'

/** A time of the hub in the reader's own zone and style. */
export function formatTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString()
}

/** The time a line claims for itself. Without an offset it is shown as it was sent. */
export function formatClaimed(claimed: string): string {
  return /(?:Z|[+-]\d\d:\d\d)$/.test(claimed)
    ? formatTime(claimed)
    : `${claimed.replace('T', ' ')} (the sender does not say its time zone)`
}

export const SOURCE_TEXT: Record<LogSource, string> = {
  hub: 'the hub itself',
  'syslog-udp': 'syslog over UDP (the sender can be forged)',
  'syslog-tcp': 'syslog over TCP',
  demo: 'demo: not from a real service',
}

/** Where a line comes from, in a few words: service and host, or the best there is. */
export function origin(line: Pick<LogLine, 'service' | 'host' | 'app'> & { sender?: string | null }) {
  const place = line.host ?? line.sender ?? null
  const parts = [line.service ?? line.app, place].filter((part) => part !== null)
  return parts.length === 0 ? 'hub' : parts.join(' on ')
}
