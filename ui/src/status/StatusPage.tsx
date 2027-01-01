import { useEffect, useState } from 'react'

import { getJson } from '../api/client'
import type { HealthKey } from '../services/HealthBadge'
import { healthKey } from '../services/HealthBadge'
import type { ServiceSummary } from '../api/types'
import { TodoBadge } from '../app/TodoBadge'
import { useSession } from '../auth/useSession'
import { getStatusTiles } from '../data'
import { useFeatureData } from '../data/useFeatureData'
import { useHubState } from '../data/useHubMode'
import './status.css'

const STATE_LABEL: Record<HealthKey, string> = {
  up: 'Up',
  degraded: 'Degraded',
  down: 'Down',
  unknown: 'Unknown',
}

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

/** How often a wall display asks for fresh health. */
export const REFRESH_MS = 60_000

/** How long one answer may take; the hub itself needs about 10 s at most. */
const LIMIT_MS = 30_000

interface StatusServices {
  list: ServiceSummary[] | null
  failed: boolean
}

/**
 * Service health for the tiles, fetched again every `REFRESH_MS`. Nothing is
 * requested while there is no tile to show, so a visitor does not get the
 * inventory for an empty page, in a hidden tab, or before the last answer is there.
 */
function useStatusServices(wanted: boolean): StatusServices {
  const [state, setState] = useState<StatusServices>({ list: null, failed: false })

  useEffect(() => {
    if (!wanted) {
      return undefined
    }
    // The request that is running, if any. Each has its own limit, so one that
    // hangs cannot leave old health on the wall.
    let running: AbortController | null = null
    let limit: number | undefined

    const load = () => {
      if (running !== null || document.hidden) {
        return
      }
      const controller = new AbortController()
      running = controller
      const settle = (next: StatusServices) => {
        if (running === controller) {
          running = null
          window.clearTimeout(limit)
          setState(next)
        }
      }
      limit = window.setTimeout(() => {
        settle({ list: null, failed: true })
        controller.abort()
      }, LIMIT_MS)
      getJson<ServiceSummary[]>('/api/services', controller.signal)
        .then((list) => settle({ list, failed: false }))
        .catch(() => settle({ list: null, failed: true }))
    }
    load()
    const timer = window.setInterval(load, REFRESH_MS)
    document.addEventListener('visibilitychange', load)
    return () => {
      const last = running
      running = null
      last?.abort()
      window.clearTimeout(limit)
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', load)
    }
  }, [wanted])

  return state
}

/**
 * The guest view: an overall state and one tile per public service. Tiles
 * show only a public label and up/down: never hostnames, addresses, URLs or
 * cameras. Which services are public is not stored yet, so live mode shows
 * an empty state.
 */
function PublishedStatus() {
  const hub = useHubState()
  const tiles = useFeatureData(getStatusTiles)
  const tileList = tiles.result?.data ?? []
  const services = useStatusServices(tileList.length > 0)

  // An outage must not read as "nothing published": say that there is no status.
  const unavailable = hub.state === 'down' || tiles.error !== null || services.failed
  const checking =
    !unavailable && (tiles.result === null || (tileList.length > 0 && services.list === null))
  const ready = !unavailable && !checking

  const entries = (ready ? tileList : []).map((tile) => {
    const service = services.list?.find((item) => item.id === tile.serviceId)
    return { tile, state: healthKey(service?.health?.status ?? null) }
  })
  const overall = overallState(entries.map((entry) => entry.state))
  const headline = unavailable
    ? { label: 'Status is unavailable right now', key: 'unknown' }
    : checking
      ? { label: 'Checking…', key: 'unknown' }
      : overall

  return (
    <div className="status">
      <p className="status-overall" data-health={headline.key} role="status">
        {headline.label}
      </p>
      <TodoBadge needs="public tiles setting" id="status-public" />
      {ready && entries.length === 0 && (
        <p className="status-note">No services are shown on this page yet.</p>
      )}
      <ul className="status-tiles">
        {entries.map(({ tile, state }) => (
          <li key={tile.serviceId} className="status-tile" data-health={state}>
            <span className="status-tile-label">{tile.label}</span>
            <span className="status-tile-state">{STATE_LABEL[state]}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The status page. Service health needs a session, so a signed-out visitor only gets a way in. */
export function StatusPage() {
  const { session } = useSession()
  if (session.state !== 'signed-out') {
    return <PublishedStatus />
  }
  return (
    <div className="status">
      <p className="status-overall" role="status">
        Sign in to see service status
      </p>
      <a href="#/">Go to sign in</a>
    </div>
  )
}
