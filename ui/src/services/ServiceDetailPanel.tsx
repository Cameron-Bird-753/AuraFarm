import { useEffect, useRef, useState } from 'react'

import { ApiError, getJson } from '../api/client'
import type { ServiceDependency, ServiceDetail } from '../api/types'
import { HealthBadge } from './HealthBadge'
import { ServiceHistory } from './ServiceHistory'
import { isOpenable } from './ServiceCard'
import { reasonText } from './reasons'
import './services.css'

/** Text on the first dependency that is degraded or down (spec section 3). */
export const FIRST_PROBLEM_TEXT = 'first problem in the chain'

/** Shown when the hub answers 404 for the selected service. */
export const NOT_IN_INVENTORY_TEXT = 'This service is no longer in the inventory'

type LoadState =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'not-found' }
  | { state: 'ready'; service: ServiceDetail }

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
 * One service's detail, loaded with `GET /api/services/{id}`: the service
 * fields and health, then "Depends on" in API order with the first broken
 * dependency marked. Loading, error with Retry and 404 states are handled here.
 * API text is rendered as plain text; only the service's own http(s) url links.
 */
export function ServiceDetailPanel({ serviceId, onClose }: ServiceDetailPanelProps) {
  const [reloadKey, setReloadKey] = useState(0)
  const [load, setLoad] = useState<LoadState>({ state: 'loading' })
  const panel = useRef<HTMLElement>(null)

  // The panel can be far from the card that opened it: below the whole list on
  // a phone. The focus scrolls it into view and lets the keyboard go on there.
  useEffect(() => {
    panel.current?.focus()
  }, [serviceId, reloadKey])

  useEffect(() => {
    const controller = new AbortController()
    setLoad({ state: 'loading' })
    getJson<ServiceDetail>(`/api/services/${encodeURIComponent(serviceId)}`, controller.signal)
      .then((service) => {
        if (!controller.signal.aborted) {
          setLoad({ state: 'ready', service })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }
        if (error instanceof ApiError && error.status === 404) {
          setLoad({ state: 'not-found' })
        } else {
          const message = error instanceof Error ? error.message : String(error)
          setLoad({ state: 'error', message })
        }
      })
    return () => {
      controller.abort()
    }
  }, [serviceId, reloadKey])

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

  if (load.state === 'loading') {
    return (
      <aside ref={panel} tabIndex={-1} className="service-detail" aria-label="Service details">
        <div className="service-detail-bar">{closeButton}</div>
        <p className="service-detail-state">Loading service…</p>
      </aside>
    )
  }

  if (load.state === 'not-found') {
    return (
      <aside ref={panel} tabIndex={-1} className="service-detail" aria-label="Service details">
        <div className="service-detail-bar">{closeButton}</div>
        <p className="service-detail-state">{NOT_IN_INVENTORY_TEXT}</p>
      </aside>
    )
  }

  if (load.state === 'error') {
    return (
      <aside
        ref={panel}
        tabIndex={-1}
        className="service-detail service-detail-error"
        aria-label="Service details"
      >
        <div className="service-detail-bar">{closeButton}</div>
        <p className="service-detail-state" role="alert">
          Could not load service: {load.message}
        </p>
        <button
          type="button"
          className="service-detail-retry"
          onClick={() => setReloadKey((key) => key + 1)}
        >
          Retry
        </button>
      </aside>
    )
  }

  const { service } = load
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
      {/* Only for the detail's own service: on a service change this unmounts
          the old section (aborting its request) instead of starting one for
          the new id while the previous service is still on screen. */}
      {service.id === serviceId && <ServiceHistory serviceId={serviceId} />}
    </aside>
  )
}
