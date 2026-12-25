import type { CaseRecord, ChatMessage, Runbook, StatusTile, UserRecord } from '../data/types'

/** Sample runbooks. The built-in "Can't reach a service" runbook is a constant, not listed here. */
export const SAMPLE_RUNBOOKS: readonly Runbook[] = [
  {
    id: 'cert-expiry',
    title: 'Certificate about to expire',
    summary: 'Find the certificate, check the renewal job, renew by hand if needed.',
  },
  {
    id: 'pool-degraded',
    title: 'Storage pool degraded',
    summary: 'Identify the failing disk, check SMART data, plan the replacement.',
  },
  {
    id: 'slow-dns',
    title: 'DNS answers slowly',
    summary: 'Compare resolvers, check the upstream, look at the cache.',
  },
]

export const SAMPLE_CASES: readonly CaseRecord[] = [
  {
    id: 'case-1',
    title: 'Docs unreachable after reboot',
    service: 'docs',
    opened: '2026-12-04T18:20:00Z',
    status: 'resolved',
    checks: ['ping pve2: pass', 'http docs: fail (HTTP 502)', 'port docs:3000: pass'],
  },
  {
    id: 'case-2',
    title: 'Scratch pool shows DEGRADED',
    service: 'storage',
    opened: '2026-12-05T09:05:00Z',
    status: 'open',
    checks: ['ping truenas: pass', 'port storage:445: pass'],
  },
  {
    id: 'case-3',
    title: 'Kitchen light unavailable',
    service: 'home',
    opened: '2026-12-06T07:40:00Z',
    status: 'open',
    checks: ['http home: warn (HTTP 301 redirect)'],
  },
]

export const SAMPLE_USERS: readonly UserRecord[] = [
  { id: 'u-owner', name: 'Alex (sample)', role: 'Owner' },
  { id: 'u-operator', name: 'Sam (sample)', role: 'Operator' },
  { id: 'u-household', name: 'Jo (sample)', role: 'Household' },
  { id: 'u-kiosk', name: 'Hall tablet (sample)', role: 'Guest / Kiosk' },
]

/** Services marked public in the sample lab: labels only, no hosts or addresses. */
export const SAMPLE_STATUS_TILES: readonly StatusTile[] = [
  { serviceId: 'dns', label: 'Name lookups' },
  { serviceId: 'media', label: 'Media server' },
  { serviceId: 'home', label: 'Home automation' },
  { serviceId: 'firewall', label: 'Internet' },
]

export const SAMPLE_CHAT: readonly ChatMessage[] = [
  { from: 'user', text: "Why can't I reach Docs?" },
  {
    from: 'assistant',
    text: 'The Docs service answers HTTP 502 while its host pve2 is up. The database connection looks reset. Next: View Docs logs, Re-run HTTP check.',
  },
]
