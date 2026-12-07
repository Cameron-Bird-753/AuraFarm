import { useEffect, useState } from 'react'

import { getJson } from '../api/client'
import type { ServiceHistory as ServiceHistoryData } from '../api/types'
import { HealthBadge } from './HealthBadge'

/** Shown while the history request is in flight. */
export const HISTORY_LOADING_TEXT = 'Loading history…'

type LoadState =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; history: ServiceHistoryData }

interface ServiceHistoryProps {
  serviceId: string
}

/**
 * "Recent health" of one service: `GET /api/services/{id}/history?limit=20`,
 * shown newest first with a health badge, reason, plain-text detail and the
 * check time. Mounted by the detail panel once the service itself has loaded,
 * so the request follows the detail; the effect aborts on unmount or when the
 * service id changes. API text is rendered as plain text.
 */
export function ServiceHistory({ serviceId }: ServiceHistoryProps) {
  const [load, setLoad] = useState<LoadState>({ state: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    setLoad({ state: 'loading' })
    getJson<ServiceHistoryData>(
      `/api/services/${encodeURIComponent(serviceId)}/history?limit=20`,
      controller.signal,
    )
      .then((history) => {
        if (!controller.signal.aborted) {
          setLoad({ state: 'ready', history })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }
        const message = error instanceof Error ? error.message : String(error)
        setLoad({ state: 'error', message })
      })
    return () => {
      controller.abort()
    }
  }, [serviceId])

  return (
    <section className="service-history">
      <h4 className="service-history-title">Recent health</h4>
      {load.state === 'loading' && <p className="service-detail-state">{HISTORY_LOADING_TEXT}</p>}
      {load.state === 'error' && (
        <p className="service-history-state">History unavailable: {load.message}</p>
      )}
      {load.state === 'ready' && load.history.events.length > 0 && (
        <ul className="history-list">
          {load.history.events.map((event, index) => (
            <li className="history-item" key={`${event.checked_at}-${index}`}>
              <HealthBadge status={event.status} />
              {event.reason !== null && <span className="history-reason">{event.reason}</span>}
              {event.detail !== null && <span className="history-detail">{event.detail}</span>}
              <time className="history-time" dateTime={event.checked_at}>
                {new Date(event.checked_at).toLocaleString()}
              </time>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
