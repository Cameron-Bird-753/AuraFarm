import { useEffect, useRef, useState } from 'react'

import { PAGE_MS } from '../api/refresh'
import type { ServiceSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { LabSetup } from '../app/LabSetup'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { serviceIdFromHash } from '../app/useHashRoute'
import { healthKey, type HealthKey } from './HealthBadge'
import { ServiceCard } from './ServiceCard'
import { ServiceDetailPanel } from './ServiceDetailPanel'

/** Order the summary line uses; zero counts are omitted. */
const HEALTH_ORDER: readonly HealthKey[] = ['up', 'degraded', 'down', 'unknown']

/** Prefix of the URL hash that names the open service. */
const SERVICE_HASH_PREFIX = '#/service/'

/** Hash of the Services list (closing the detail panel returns here). */
const SERVICES_HASH = '#/services'

/** Replace the current URL hash without adding a history entry. */
function replaceHash(hash: string) {
  if (window.location.hash !== hash) {
    window.history.replaceState(null, '', hash)
  }
}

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
 * The services screen: load `GET /api/services`, keep it up to date,
 * and show loading, error with Retry, empty or the grouped service
 * list. The summary line counts every health value above the groups. A card's
 * name opens the detail panel; Close and Escape close it and return focus to
 * that card's name button. The open service id lives in the URL hash, so a
 * reload reopens the panel and a hashchange opens or closes it.
 */
export function ServicesPage() {
  const [grouping, setGrouping] = useState<Grouping>('host')
  const load = useApi<ServiceSummary[]>('/api/services', PAGE_MS)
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

  function openService(serviceId: string) {
    setSelectedId(serviceId)
    replaceHash(`${SERVICE_HASH_PREFIX}${encodeURIComponent(serviceId)}`)
  }

  function closeService() {
    setSelectedId(null)
    replaceHash(SERVICES_HASH)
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
      <LoadError
        what="services"
        message={load.message}
        onRetry={load.retry}
      />
    )
  }

  if (load.data.length === 0) {
    return (
      <>
        <p className="services-state">No services in the inventory</p>
        <LabSetup empty />
      </>
    )
  }

  return (
    <div className="services-page">
      <OldData of={[load.old]} />
      <p className="services-summary">{summaryText(load.data)}</p>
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
          {groupServices(load.data, grouping).map((group) => (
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
