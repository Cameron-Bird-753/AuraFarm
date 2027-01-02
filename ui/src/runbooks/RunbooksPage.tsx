import { useRef, useState } from 'react'

import type { ServiceSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { LoadError } from '../app/LoadError'
import type { Runbook, RunbookList } from '../data/types'
import { Walk } from './Walk'
import './runbooks.css'

/** One runbook: choose the service, then walk the steps. */
function RunbookPanel({
  id,
  serviceId,
  onService,
}: {
  id: string
  serviceId: string
  onService: (id: string) => void
}) {
  const runbook = useApi<Runbook>(`/api/runbooks/${encodeURIComponent(id)}`)
  const services = useApi<ServiceSummary[]>('/api/services')
  const list = services.state === 'ready' ? services.data : []
  const chosen = list.find((service) => service.id === serviceId) ?? list[0] ?? null

  if (runbook.state === 'loading') {
    return <p className="runbook-note">Loading the runbook…</p>
  }
  if (runbook.state === 'error') {
    return <LoadError what="the runbook" message={runbook.message} onRetry={runbook.retry} />
  }
  return (
    <>
      <h3>{runbook.data.title}</h3>
      <p className="runbook-note">{runbook.data.summary}</p>
      {services.state === 'error' && (
        <LoadError what="services" message={services.message} onRetry={services.retry} />
      )}
      <div className="runbook-choice">
        <label htmlFor="runbook-service">Service</label>
        <select
          id="runbook-service"
          value={chosen?.id ?? ''}
          disabled={list.length === 0}
          onChange={(event) => onService(event.target.value)}
        >
          {list.length === 0 && (
            <option value="">
              {services.state === 'loading'
                ? 'Loading…'
                : services.state === 'error'
                  ? 'Not loaded'
                  : 'No services in the inventory'}
            </option>
          )}
          {list.map((service) => (
            <option key={service.id} value={service.id}>
              {service.name}
            </option>
          ))}
        </select>
      </div>
      <Walk key={`${id} ${chosen?.id ?? ''}`} runbook={runbook.data} service={chosen} />
    </>
  )
}

/** The runbooks page: the hub's runbooks (`/api/runbooks`) and the one that is open. */
export function RunbooksPage() {
  const library = useApi<RunbookList>('/api/runbooks')
  const [picked, setPicked] = useState<string | null>(null)
  const [serviceId, setServiceId] = useState('')
  const panel = useRef<HTMLElement>(null)

  if (library.state === 'loading') {
    return <p className="runbook-note">Loading runbooks…</p>
  }
  if (library.state === 'error') {
    return <LoadError what="runbooks" message={library.message} onRetry={library.retry} />
  }
  const { runbooks, errors } = library.data
  const open = picked ?? runbooks[0]?.id ?? null
  return (
    <div className="runbooks">
      <section aria-labelledby="runbook-list-title">
        <h3 id="runbook-list-title">What is wrong?</h3>
        {runbooks.length === 0 && (
          <p className="runbook-note">
            No runbooks. The hub reads them from its runbooks folder when it starts.
          </p>
        )}
        <ul className="runbook-list">
          {runbooks.map((runbook) => (
            <li key={runbook.id}>
              <button
                type="button"
                className="runbook-item"
                aria-pressed={runbook.id === open}
                onClick={() => {
                  setPicked(runbook.id)
                  // The steps are below the whole list on a phone.
                  panel.current?.focus()
                }}
              >
                <strong>{runbook.title}</strong>
                <span className="runbook-note">{runbook.summary}</span>
              </button>
            </li>
          ))}
        </ul>
        {errors.length > 0 && (
          <div className="runbook-errors">
            <p>
              {errors.length === 1
                ? 'One runbook is left out, because of an error in its file:'
                : `${errors.length} runbooks are left out, because of errors in their files:`}
            </p>
            <ul>
              {errors.map((error) => (
                <li key={error.file}>
                  <strong>{error.file}</strong>: {error.message}
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>
      {open !== null && (
        <section ref={panel} tabIndex={-1} className="runbook-run" aria-label="Runbook">
          <RunbookPanel key={open} id={open} serviceId={serviceId} onService={setServiceId} />
        </section>
      )}
    </div>
  )
}
