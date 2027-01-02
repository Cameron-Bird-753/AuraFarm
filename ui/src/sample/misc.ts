import type { ChatMessage, StatusTile } from '../data/types'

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
