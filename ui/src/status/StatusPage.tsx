import type { HealthKey } from '../services/HealthBadge'
import { healthKey } from '../services/HealthBadge'
import type { ServiceSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { TodoBadge } from '../app/TodoBadge'
import { getStatusTiles } from '../data'
import { useFeatureData } from '../data/useFeatureData'
import './status.css'

/** The overall state for a set of tile states. */
export function overallState(states: readonly HealthKey[]): { label: string; key: HealthKey } {
  if (states.length === 0) {
    return { label: 'No status published yet', key: 'unknown' }
  }
  if (states.includes('down')) {
    return { label: 'Some services are down', key: 'down' }
  }
  if (states.includes('degraded')) {
    return { label: 'Some services are slow or degraded', key: 'degraded' }
  }
  if (states.every((state) => state === 'up')) {
    return { label: 'All services are running', key: 'up' }
  }
  return { label: 'Status partly unknown', key: 'unknown' }
}

/**
 * The guest view: an overall state and one tile per public service. Tiles
 * show only a public label and up/down: never hostnames, addresses, URLs or
 * cameras. Which services are public is not stored yet, so live mode shows
 * an empty state.
 */
export function StatusPage() {
  const tiles = useFeatureData(getStatusTiles)
  const services = useApi<ServiceSummary[]>('/api/services')
  const list = services.state === 'ready' ? services.data : []

  const entries = (tiles.result?.data ?? []).map((tile) => {
    const service = list.find((item) => item.id === tile.serviceId)
    return { tile, state: healthKey(service?.health?.status ?? null) }
  })
  const overall = overallState(entries.map((entry) => entry.state))

  return (
    <div className="status">
      <p className="status-overall" data-health={overall.key} role="status">
        {overall.label}
      </p>
      <TodoBadge needs="public tiles setting" id="status-public" />
      {tiles.result !== null && entries.length === 0 && (
        <p className="status-note">No services are shown on this page yet.</p>
      )}
      {tiles.error !== null && <p role="alert">Could not load the status tiles.</p>}
      <ul className="status-tiles">
        {entries.map(({ tile, state }) => (
          <li key={tile.serviceId} className="status-tile" data-health={state}>
            <span className="status-tile-label">{tile.label}</span>
            <span className="status-tile-state">{state === 'up' ? 'Up' : state === 'unknown' ? 'Unknown' : state === 'down' ? 'Down' : 'Degraded'}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
