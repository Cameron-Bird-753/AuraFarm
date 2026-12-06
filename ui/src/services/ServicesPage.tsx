import { useEffect, useRef, useState } from 'react'

import { getJson } from '../api/client'
import type { ServiceSummary } from '../api/types'
import { healthKey, type HealthKey } from './HealthBadge'
import { ServiceCard } from './ServiceCard'
import { ServiceDetailPanel } from './ServiceDetailPanel'

/** Order the summary line uses; zero counts are omitted. */
const HEALTH_ORDER: readonly HealthKey[] = ['up', 'degraded', 'down', 'unknown']

/** Prefix of the URL hash that names the open service. */
const SERVICE_HASH_PREFIX = '#/service/'

/**
 * The service id in a `#/service/<encoded id>` hash, or null when the hash is
 * not a service hash (or cannot be decoded).
 */
export function serviceIdFromHash(hash: string): string | null {
  if (!hash.startsWith(SERVICE_HASH_PREFIX)) {
    return null
  }
  const encoded = hash.slice(SERVICE_HASH_PREFIX.length)
  if (encoded === '') {
    return null
  }
  try {
    return decodeURIComponent(encoded)
  } catch {
    return null
  }
}

/** Replace the current URL hash without adding a history entry. */
function replaceHash(hash: string) {
  if (window.location.hash !== hash) {
    window.history.replaceState(null, '', hash)
  }
}

/** Clear the URL hash without adding a history entry. */
function clearHash() {
  if (window.location.hash !== '') {
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
  }
}

type LoadState =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; services: ServiceSummary[] }

type Grouping = 'host' | 'category'

interface ServiceGroup {
  name: string
  services: ServiceSummary[]
}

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

/** Group services by `grouping`; group names and services are sorted by name. */
function groupServices(services: ServiceSummary[], grouping: Grouping): ServiceGroup[] {
  const groups = new Map<string, ServiceSummary[]>()
  for (const service of services) {
    const name = service[grouping]
    const existing = groups.get(name)
    if (existing === undefined) {
      groups.set(name, [service])
    } else {
      existing.push(service)
    }
  }
  return [...groups.entries()]
    .map(([name, items]) => ({
      name,
      services: [...items].sort((left, right) => left.name.localeCompare(right.name)),
    }))
    .sort((left, right) => left.name.localeCompare(right.name))
}

/**
 * The services screen: load `GET /api/services` once on mount (abort on
 * unmount) and show loading, error with Retry, empty or the grouped service
 * list. The summary line counts every health value above the groups. A card's
 * name opens the detail panel; Close and Escape close it and return focus to
 * that card's name button. The open service id lives in the URL hash, so a
 * reload reopens the panel and a hashchange opens or closes it.
 */
export function ServicesPage() {
  const [reloadKey, setReloadKey] = useState(0)
  const [grouping, setGrouping] = useState<Grouping>('host')
  const [load, setLoad] = useState<LoadState>({ state: 'loading' })
  const [selectedId, setSelectedId] = useState<string | null>(() =>
    serviceIdFromHash(window.location.hash),
  )
  const nameButtons = useRef(new Map<string, HTMLButtonElement>())

  useEffect(() => {
    function handleHashChange() {
      setSelectedId(serviceIdFromHash(window.location.hash))
    }
    window.addEventListener('hashchange', handleHashChange)
    return () => {
      window.removeEventListener('hashchange', handleHashChange)
    }
  }, [])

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

  function openService(serviceId: string) {
    setSelectedId(serviceId)
    replaceHash(`${SERVICE_HASH_PREFIX}${encodeURIComponent(serviceId)}`)
  }

  function closeService() {
    setSelectedId(null)
    clearHash()
    if (selectedId !== null) {
      nameButtons.current.get(selectedId)?.focus()
    }
  }

  function setNameButton(serviceId: string, element: HTMLButtonElement | null) {
    if (element === null) {
      nameButtons.current.delete(serviceId)
    } else {
      nameButtons.current.set(serviceId, element)
    }
  }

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
      <div className="services-controls">
        <label htmlFor="services-group-by">Group by</label>
        <select
          id="services-group-by"
          value={grouping}
          onChange={(event) => setGrouping(event.target.value as Grouping)}
        >
          <option value="host">host</option>
          <option value="category">category</option>
        </select>
      </div>
      <div className="services-layout">
        <div className="service-groups">
          {groupServices(load.services, grouping).map((group) => (
            <section className="service-group" key={group.name}>
              <h3 className="service-group-title">{group.name}</h3>
              <ul className="service-list">
                {group.services.map((service) => (
                  <li className="service-list-item" key={service.id}>
                    <ServiceCard
                      service={service}
                      onOpen={openService}
                      nameButtonRef={(element) => setNameButton(service.id, element)}
                    />
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        {selectedId !== null && (
          <ServiceDetailPanel serviceId={selectedId} onClose={closeService} />
        )}
      </div>
    </div>
  )
}
