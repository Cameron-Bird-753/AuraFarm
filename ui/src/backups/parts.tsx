import { reasonText } from '../services/reasons'
import { gapText, mergeGaps } from './format'
import type { Gap, ReadError, ServiceRef } from './types'

/** Links to the services a guest carries. */
export function ServiceLinks({ services }: { services: ServiceRef[] }) {
  return services.map((service) => (
    <a
      key={service.id}
      className="backups-service"
      href={`#/service/${encodeURIComponent(service.id)}`}
    >
      {service.name}
    </a>
  ))
}

/** Instances that did not answer, and what the others did not show. */
export function NotRead({ errors, gaps }: { errors: ReadError[]; gaps: Gap[] }) {
  if (errors.length === 0 && gaps.length === 0) {
    return null
  }
  return (
    <section aria-labelledby="not-read-title">
      <h3 id="not-read-title">What could not be read</h3>
      <ul className="backups-gaps">
        {errors.map((error) => (
          <li key={error.instance} data-kind="error">
            <strong>{error.instance}</strong>: nothing could be read. {reasonText(error.reason)}
          </li>
        ))}
        {mergeGaps(gaps).map((gap) => (
          <li key={`${gap.instance} ${gap.area} ${gap.where} ${gap.reason}`}>
            <strong>{gap.instance}</strong>: {gapText(gap)}
          </li>
        ))}
      </ul>
    </section>
  )
}
