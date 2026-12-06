import { useEffect, useState } from 'react'

import { getJson } from '../api/client'
import type { ServiceSummary } from '../api/types'
import { healthKey, type HealthKey } from './HealthBadge'
import { ServiceCard } from './ServiceCard'

/** Order the summary line uses; zero counts are omitted. */
const HEALTH_ORDER: readonly HealthKey[] = ['up', 'degraded', 'down', 'unknown']

type LoadState =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; services: ServiceSummary[] }

/** Count each health value across `services`, in a stable order, skipping zeros. */
export function summaryText(services: ServiceSummary[]): string {
  const counts: Record<HealthKey, number> = { up: 0, degraded: 0, down: 0, unknown: 0 }
  for (const service of services) {
    counts[healthKey(service.health?.status ?? null)] += 1
  }
  return HEALTH_ORDER.filter((key) => counts[key] > 0)
    .map((key) => `${counts[key]} ${key}`)
    .join(' · ')
}

/**
 * The services screen: load `GET /api/services` once on mount (abort on
 * unmount) and show loading, error with Retry, empty or the service list.
 */
export function ServicesPage() {
  const [reloadKey, setReloadKey] = useState(0)
  const [load, setLoad] = useState<LoadState>({ state: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    setLoad({ state: 'loading' })
    getJson<ServiceSummary[]>('/api/services', controller.signal)
      .then((services) => {
        if (!controller.signal.aborted) {
          setLoad({ state: 'ready', services })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          const message = error instanceof Error ? error.message : String(error)
          setLoad({ state: 'error', message })
        }
      })
    return () => {
      controller.abort()
    }
  }, [reloadKey])

  if (load.state === 'loading') {
    return <p className="services-state">Loading services…</p>
  }

  if (load.state === 'error') {
    return (
      <div className="services-state services-error" role="alert">
        <p className="services-error-message">Could not load services: {load.message}</p>
        <button type="button" onClick={() => setReloadKey((key) => key + 1)}>
          Retry
        </button>
      </div>
    )
  }

  if (load.services.length === 0) {
    return <p className="services-state">No services in the inventory</p>
  }

  return (
    <div className="services-page">
      <p className="services-summary">{summaryText(load.services)}</p>
      <ul className="service-list">
        {load.services.map((service) => (
          <li className="service-list-item" key={service.id}>
            <ServiceCard service={service} />
          </li>
        ))}
      </ul>
    </div>
  )
}
