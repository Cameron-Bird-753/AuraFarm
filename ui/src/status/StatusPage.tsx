import { useDeclareSample } from '../app/SampleData'
import { useSession } from '../auth/useSession'
import { getPublicStatus } from '../data'
import type { PublicService } from '../api/types'
import { useHubMode, useHubState } from '../data/useHubMode'
import { useLive } from '../data/useLive'
import './status.css'

type State = PublicService['status']

const STATE_LABEL: Record<State, string> = { up: 'Up', down: 'Down', unknown: 'Unknown' }

/** A state the page knows; anything else from the hub is no news. */
function known(state: string): State {
  return state === 'up' || state === 'down' ? state : 'unknown'
}

/** The overall state for a set of tile states. */
export function overallState(states: readonly State[]): { label: string; key: State } {
  if (states.length === 0) {
    return { label: 'No status published yet', key: 'unknown' }
  }
  if (states.includes('down')) {
    return { label: 'Some services are down', key: 'down' }
  }
  if (states.every((state) => state === 'up')) {
    return { label: 'All services are running', key: 'up' }
  }
  return { label: 'Status partly unknown', key: 'unknown' }
}

/**
 * The guest view, open to everyone: an overall state and one tile per service that an
 * admin put in `status.yaml`. The hub sends only the public name and up or down. Old
 * answers are not shown at all: a wall display must not say "up" during an outage.
 */
export function StatusPage() {
  const { session } = useSession()
  const hub = useHubState()
  const { data, error, old } = useLive(getPublicStatus)
  const signedOut = session.state === 'signed-out'
  useDeclareSample(useHubMode() === 'demo' && data !== null && data.length > 0)

  // An outage must not read as "nothing published": say that there is no status.
  const unavailable = error !== null || hub.state === 'down'
  const tiles = data === null || old !== null || unavailable ? null : data
  const headline = unavailable
    ? { label: 'Status is unavailable right now', key: 'unknown' }
    : tiles === null
      ? { label: 'Checking…', key: 'unknown' }
      : tiles.length === 0 && signedOut
        ? { label: 'Sign in to see service status', key: 'unknown' }
        : overallState(tiles.map((tile) => known(tile.status)))

  return (
    <div className="status">
      <p className="status-overall" data-health={headline.key} role="status">
        {headline.label}
      </p>
      {tiles?.length === 0 && !signedOut && (
        <p className="status-note">
          No services are shown on this page yet. An admin chooses them in the file status.yaml,
          next to the inventory. A degraded service shows as up here.
        </p>
      )}
      {tiles !== null && tiles.length > 0 && (
        <ul className="status-tiles">
          {tiles.map((tile, index) => (
            <li key={index} className="status-tile" data-health={known(tile.status)}>
              <span className="status-tile-label">{tile.name}</span>
              <span className="status-tile-state">{STATE_LABEL[known(tile.status)]}</span>
            </li>
          ))}
        </ul>
      )}
      {signedOut && <a href="#/">Go to sign in</a>}
    </div>
  )
}
