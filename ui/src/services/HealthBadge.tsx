import type { HealthStatus } from '../api/types'

/** A health value as the UI shows it: the API status, or `unknown` for null. */
export type HealthKey = HealthStatus | 'unknown'

const KNOWN: readonly string[] = ['up', 'degraded', 'down']

/** Map a service health status (null, or one this UI does not know) to the badge's key. */
export function healthKey(status: HealthStatus | null): HealthKey {
  return status !== null && KNOWN.includes(status) ? status : 'unknown'
}

interface HealthBadgeProps {
  status: HealthStatus | null
}

/**
 * One health value as text and colour. The text is always rendered; the colour
 * comes from the `--health-*` CSS variables via the `data-health` attribute.
 */
export function HealthBadge({ status }: HealthBadgeProps) {
  const key = healthKey(status)
  return (
    <span className="health-badge" data-health={key}>
      {key}
    </span>
  )
}
