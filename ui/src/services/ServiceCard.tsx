import type { ReactNode, Ref } from 'react'

import type { ServiceSummary } from '../api/types'
import { HealthBadge } from './HealthBadge'
import { reasonText } from './reasons'
import './services.css'

/** A service url may become a link only when it is an http(s) url (spec section 0). */
export function isOpenable(url: string | null): url is string {
  return url !== null && (url.startsWith('http://') || url.startsWith('https://'))
}

interface ServiceCardProps {
  service: ServiceSummary
  /** Called with the service id when the card's name button is activated. */
  onOpen: (serviceId: string) => void
  /** Lets the page return focus to this card's name button when the panel closes. */
  nameButtonRef?: Ref<HTMLButtonElement>
  /** Optional slot in the card header, e.g. the dashboard's pin toggle. */
  actions?: ReactNode
}

/**
 * One inventory service: name, host, category, health badge, and the health's
 * reason and detail when present. The name is a button that opens the detail
 * panel. API text is rendered as plain text; only the service's own http(s) url
 * becomes an "Open" link.
 */
export function ServiceCard({ service, onOpen, nameButtonRef, actions }: ServiceCardProps) {
  const health = service.health
  return (
    <article className="service-card">
      <header className="service-card-header">
        <h4 className="service-card-title">
          <button
            type="button"
            className="service-card-name"
            ref={nameButtonRef}
            onClick={() => onOpen(service.id)}
          >
            {service.name}
          </button>
        </h4>
        <HealthBadge status={health?.status ?? null} />
        {actions}
      </header>
      <dl className="service-card-meta">
        <div className="service-card-field">
          <dt>Host</dt>
          <dd>{service.host}</dd>
        </div>
        <div className="service-card-field">
          <dt>Category</dt>
          <dd>{service.category}</dd>
        </div>
      </dl>
      {health?.reason != null && <p className="service-card-reason">Reason: {reasonText(health.reason)}</p>}
      {health?.detail != null && <p className="service-card-detail">{health.detail}</p>}
      {isOpenable(service.url) && (
        <a className="service-card-open" href={service.url} target="_blank" rel="noreferrer noopener">
          Open
        </a>
      )}
    </article>
  )
}
