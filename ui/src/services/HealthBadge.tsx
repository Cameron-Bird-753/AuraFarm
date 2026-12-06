import type { HealthStatus } from '../api/types'

/** A health value as the UI shows it: the API status, or `unknown` for null. */
export type HealthKey = HealthStatus | 'unknown'

/** Map a service health status (which may be null) to the badge's key. */
export function healthKey(status: HealthStatus | null): HealthKey {
  return status ?? 'unknown'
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
