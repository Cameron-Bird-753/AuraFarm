import type { ChatMessage } from '../data/types'

export const SAMPLE_CHAT: readonly ChatMessage[] = [
  { from: 'user', text: "Why can't I reach Docs?" },
  {
    from: 'assistant',
    text: 'The Docs service answers HTTP 502 while its host pve2 is up. The database connection looks reset. Next: View Docs logs, Re-run HTTP check.',
  },
]
