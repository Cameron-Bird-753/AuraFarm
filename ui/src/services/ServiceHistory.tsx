import { useEffect, useState } from 'react'

import { getJson, STORE_CLOSED } from '../api/client'
import type { ServiceHistory as ServiceHistoryData } from '../api/types'
import { HealthBadge } from './HealthBadge'
import { reasonText } from './reasons'

/** Shown while the history request is in flight. */
export const HISTORY_LOADING_TEXT = 'Loading history…'

/** Shown when the hub says that its store is not open. */
export const HISTORY_NOT_RECORDING_TEXT = 'History is not being recorded'

/** Shown when the service has no entity, so no instance records its health. */
export const NO_SOURCE_TEXT = 'No health source for this service'

/** Shown when the instance has an empty history. */
export const NO_EVENTS_TEXT = 'No health changes recorded yet'

type LoadState =
  | { state: 'loading' }
  | { state: 'error'; message: string; notRecording: boolean }
  | { state: 'ready'; history: ServiceHistoryData }

interface ServiceHistoryProps {
  serviceId: string
}

/**
 * "Recent health" of one service: `GET /api/services/{id}/history?limit=20`,
 * shown newest first with a health badge, reason, plain-text detail and the
 * check time. Mounted by the detail panel once the service itself has loaded,
 * so the request follows the detail; the effect aborts on unmount or when the
 * service id changes. Loading, error with Retry, 503, no-source and empty
 * states follow spec section 2. API text is rendered as plain text.
 */
export function ServiceHistory({ serviceId }: ServiceHistoryProps) {
  const [reloadKey, setReloadKey] = useState(0)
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
        const notRecording = message === STORE_CLOSED
        setLoad({ state: 'error', message, notRecording })
      })
    return () => {
      controller.abort()
    }
  }, [serviceId, reloadKey])

  return (
    <section className="service-history">
      <h4 className="service-history-title">Recent health</h4>
      {load.state === 'loading' && <p className="service-detail-state">{HISTORY_LOADING_TEXT}</p>}
      {load.state === 'error' && (
        <div className="service-history-error">
          <p className="service-history-state">
            {load.notRecording ? HISTORY_NOT_RECORDING_TEXT : `History unavailable: ${load.message}`}
          </p>
          <button
            type="button"
            className="service-detail-retry"
            onClick={() => setReloadKey((key) => key + 1)}
          >
            Retry
          </button>
        </div>
      )}
      {load.state === 'ready' && load.history.instance === null && (
        <p className="service-history-state">{NO_SOURCE_TEXT}</p>
      )}
      {load.state === 'ready' &&
        load.history.instance !== null &&
        load.history.events.length === 0 && (
          <p className="service-history-state">{NO_EVENTS_TEXT}</p>
        )}
      {load.state === 'ready' && load.history.events.length > 0 && (
        <ul className="history-list">
          {load.history.events.map((event, index) => (
            <li className="history-item" key={`${event.checked_at}-${index}`}>
              <HealthBadge status={event.status} />
              {event.reason !== null && <span className="history-reason">{reasonText(event.reason)}</span>}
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
