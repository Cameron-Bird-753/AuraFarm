import type { ServiceSummary } from '../api/types'
import { HealthBadge } from './HealthBadge'
import './services.css'

/** A service url may become a link only when it is an http(s) url (spec section 0). */
export function isOpenable(url: string | null): url is string {
  return url !== null && (url.startsWith('http://') || url.startsWith('https://'))
}

interface ServiceCardProps {
  service: ServiceSummary
}

/**
 * One inventory service: name, host, category, health badge, and the health's
 * reason and detail when present. API text is rendered as plain text; only the
 * service's own http(s) url becomes an "Open" link.
 */
export function ServiceCard({ service }: ServiceCardProps) {
  const health = service.health
  return (
    <article className="service-card">
      <header className="service-card-header">
        <h4 className="service-card-title">{service.name}</h4>
        <HealthBadge status={health?.status ?? null} />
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
      {health?.reason != null && <p className="service-card-reason">Reason: {health.reason}</p>}
      {health?.detail != null && <p className="service-card-detail">{health.detail}</p>}
      {isOpenable(service.url) && (
        <a className="service-card-open" href={service.url} target="_blank" rel="noreferrer noopener">
          Open
        </a>
      )}
    </article>
  )
}
