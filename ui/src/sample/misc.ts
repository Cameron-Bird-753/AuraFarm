import type { ChatMessage, Runbook, StatusTile } from '../data/types'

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
