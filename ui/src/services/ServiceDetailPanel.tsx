import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, getJson } from '../api/client'
import type { ServiceDependency, ServiceDetail } from '../api/types'
import { RetryButton } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { useLive } from '../data/useLive'
import { HealthBadge } from './HealthBadge'
import { ServiceHistory } from './ServiceHistory'
import { isOpenable } from './ServiceCard'
import { reasonText } from './reasons'
import './services.css'

/** Text on the first dependency that is degraded or down (spec section 3). */
export const FIRST_PROBLEM_TEXT = 'first problem in the chain'

/** Shown when the hub answers 404 for the selected service. */
export const NOT_IN_INVENTORY_TEXT = 'This service is no longer in the inventory'

interface ServiceDetailPanelProps {
  serviceId: string
  /** Close the panel; also called on Escape. */
  onClose: () => void
}

/** Index of the first dependency that is degraded or down, or -1. Unknown health is no problem found. */
export function firstProblemIndex(dependencies: ServiceDependency[]): number {
  return dependencies.findIndex(
    ({ health_status: status }) => status === 'degraded' || status === 'down',
  )
}

/**
 * One service's detail, read with `GET /api/services/{id}` and kept up to date: the service
 * fields and health, then "Depends on" in API order with the first broken
 * dependency marked. Loading, error with Retry and 404 states are handled here.
 * API text is rendered as plain text; only the service's own http(s) url links.
 */
export function ServiceDetailPanel({ serviceId, onClose }: ServiceDetailPanelProps) {
  const [retries, setRetries] = useState(0)
  const load = useCallback(
    (signal: AbortSignal) =>
      getJson<ServiceDetail>(`/api/services/${encodeURIComponent(serviceId)}`, signal),
    [serviceId],
  )
  const { data: service, error, old, refresh } = useLive(load)
  const panel = useRef<HTMLElement>(null)

  // The panel can be far from the card that opened it: below the whole list on
  // a phone. The focus scrolls it into view and lets the keyboard go on there.
  useEffect(() => {
    panel.current?.focus()
  }, [serviceId, retries])

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [onClose])

  const closeButton = (
    <button type="button" className="service-detail-close" onClick={onClose}>
      Close
    </button>
  )

  // Also when it was there before: it is gone from the inventory, not just unreadable.
  const gone = error instanceof ApiError && error.status === 404

  if (service === null && error === null) {
    return (
      <aside ref={panel} tabIndex={-1} className="service-detail" aria-label="Service details">
        <div className="service-detail-bar">{closeButton}</div>
        <p className="service-detail-state">Loading service…</p>
      </aside>
    )
  }

  if (gone) {
    return (
      <aside ref={panel} tabIndex={-1} className="service-detail" aria-label="Service details">
        <div className="service-detail-bar">{closeButton}</div>
        <p className="service-detail-state">{NOT_IN_INVENTORY_TEXT}</p>
      </aside>
    )
  }

  if (service === null) {
    return (
      <aside
        ref={panel}
        tabIndex={-1}
        className="service-detail service-detail-error"
        aria-label="Service details"
      >
        <div className="service-detail-bar">{closeButton}</div>
        <p className="service-detail-state" role="alert">
          Could not load service: {error?.message}
        </p>
        <RetryButton className="service-detail-retry" onRetry={() => {
            setRetries((count) => count + 1)
            refresh()
          }} />
      </aside>
    )
  }

  const health = service.health
  const problemIndex = firstProblemIndex(service.dependencies)

  return (
    <aside ref={panel} tabIndex={-1} className="service-detail" aria-label="Service details">
      <header className="service-detail-header">
        <h3 className="service-detail-title">{service.name}</h3>
        <div className="service-detail-actions">
          <HealthBadge status={health?.status ?? null} />
          {closeButton}
        </div>
      </header>
      <OldData of={[old]} />
      <dl className="service-detail-meta">
        <div className="service-detail-field">
          <dt>Host</dt>
          <dd>{service.host}</dd>
        </div>
        <div className="service-detail-field">
          <dt>Category</dt>
          <dd>{service.category}</dd>
        </div>
        {service.entity !== null && (
          <div className="service-detail-field">
            <dt>Entity</dt>
            <dd>{service.entity}</dd>
          </div>
        )}
      </dl>
      {health?.reason != null && <p className="service-detail-reason">Reason: {reasonText(health.reason)}</p>}
      {health?.detail != null && <p className="service-detail-detail">{health.detail}</p>}
      {isOpenable(service.url) && (
        <a
          className="service-detail-open"
          href={service.url}
          target="_blank"
          rel="noreferrer noopener"
        >
          Open
        </a>
      )}
      <section className="service-detail-dependencies">
        <h4 className="service-detail-dependencies-title">Depends on</h4>
        {service.dependencies.length === 0 ? (
          <p className="service-detail-empty">No dependencies recorded</p>
        ) : (
          <ul className="dependency-list">
            {service.dependencies.map((dependency, index) => (
              <li className="dependency-item" key={`${dependency.id}-${index}`}>
                <span className="dependency-name">{dependency.name}</span>
                <HealthBadge status={dependency.health_status} />
                {index === problemIndex && (
                  <span className="dependency-first-problem">{FIRST_PROBLEM_TEXT}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      <ServiceHistory serviceId={serviceId} />
    </aside>
  )
}
