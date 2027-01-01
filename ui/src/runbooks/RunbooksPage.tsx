import { useEffect, useRef, useState } from 'react'

import { getJson } from '../api/client'
import type { ServiceDetail, ServiceSummary, Topology } from '../api/types'
import { useApi } from '../api/useApi'
import { LoadError } from '../app/LoadError'
import { TodoBadge } from '../app/TodoBadge'
import { useWriteLimit, WriteLimit } from '../auth/limits'
import { runCheck, getRunbooks } from '../data'
import type { CheckResult } from '../data/types'
import { useFeatureData } from '../data/useFeatureData'
import { useHubMode } from '../data/useHubMode'
import { buildSteps, CANT_REACH, currentIndex, type RunbookStep, type StepMark } from './cantReach'
import './runbooks.css'

type DetailState =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; detail: ServiceDetail }

function Walk({ steps }: { steps: RunbookStep[] }) {
  const canWrite = useWriteLimit() === null
  const [marks, setMarks] = useState<Record<string, StepMark>>({})
  const [results, setResults] = useState<Record<string, CheckResult | 'running' | { failure: string }>>({})

  const epoch = useRef(0)
  const current = currentIndex(steps, marks)
  const failed = steps.findIndex((item) => marks[item.id] === 'fail')
  const stopAt = failed === -1 ? -1 : failed

  function run(item: RunbookStep) {
    if (item.check === null || item.service === null) {
      return
    }
    const startedEpoch = epoch.current
    const settle = (value: CheckResult | { failure: string }) => {
      if (epoch.current === startedEpoch) {
        setResults((previous) => ({ ...previous, [item.id]: value }))
      }
    }
    setResults((previous) => ({ ...previous, [item.id]: 'running' }))
    runCheck(item.service, item.check)
      .then(({ data }) => settle(data))
      .catch((error: unknown) =>
        settle({ failure: error instanceof Error ? error.message : String(error) }),
      )
  }

  function mark(item: RunbookStep, value: StepMark) {
    setMarks((previous) => ({ ...previous, [item.id]: value }))
  }

  return (
    <>
      <WriteLimit />
      <ol className="runbook-steps">
        {steps.map((item, index) => {
          const result = results[item.id]
          const reachable = index <= current && (stopAt === -1 || index <= stopAt)
          const likelyCause = marks[item.id] === 'fail'
          return (
            <li key={item.id} className="runbook-step" data-mark={marks[item.id] ?? 'none'}>
              <p className="runbook-step-title">
                {index + 1}. {item.title}
                {item.target !== null && item.id !== 'client' && <> · {item.target}</>}
              </p>
              {item.skipped && <p className="runbook-note">skipped: not in inventory</p>}
              {!item.skipped && (
                <div className="runbook-buttons">
                  {item.check !== null && (
                    <button
                      type="button"
                      disabled={!canWrite || !reachable || result === 'running'}
                      onClick={() => run(item)}
                    >
                      Run
                    </button>
                  )}
                  <button type="button" disabled={!reachable} onClick={() => mark(item, 'pass')}>
                    Mark pass
                  </button>
                  <button type="button" disabled={!reachable} onClick={() => mark(item, 'fail')}>
                    Mark fail
                  </button>
                </div>
              )}
              {!item.skipped && item.check === null && item.id !== 'client' && (
                <p className="runbook-note">No automatic check: look by hand.</p>
              )}
              {result === 'running' && <p className="runbook-note">Running…</p>}
              {typeof result === 'object' && 'failure' in result && (
                <p className="runbook-note" role="alert">
                  The check could not be run: {result.failure}
                </p>
              )}
              {typeof result === 'object' && 'outcome' in result && (
                <p className="runbook-note">
                  {result.outcome}: {result.detail}
                </p>
              )}
              {marks[item.id] === 'pass' && <p className="runbook-note">Marked pass</p>}
              {likelyCause && <p className="runbook-cause">Marked fail: likely cause here</p>}
            </li>
          )
        })}
      </ol>
      <TodoBadge needs="raw sockets or a subprocess" id="console-checks" />
      {current === steps.length && (
        <p className="runbook-note">Every step passed or was skipped: nothing found on this chain.</p>
      )}
      <button
        type="button"
        onClick={() => {
          epoch.current += 1
          setMarks({})
          setResults({})
        }}
      >
        Start over
      </button>
    </>
  )
}

function CantReachRunbook() {
  const mode = useHubMode()
  const services = useApi<ServiceSummary[]>('/api/services')
  const topology = useApi<Topology>('/api/topology')
  const [serviceId, setServiceId] = useState('')
  const [started, setStarted] = useState<{ service: string; attempt: number } | null>(null)
  const [detail, setDetail] = useState<DetailState>({ state: 'idle' })

  useEffect(() => {
    if (started === null) {
      return undefined
    }
    const controller = new AbortController()
    getJson<ServiceDetail>(`/api/services/${encodeURIComponent(started.service)}`, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setDetail({ state: 'ready', detail: data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setDetail({ state: 'error', message: error instanceof Error ? error.message : String(error) })
        }
      })
    return () => {
      controller.abort()
    }
  }, [started])

  const list = services.state === 'ready' ? services.data : []
  const chosen = serviceId !== '' ? serviceId : (list[0]?.id ?? '')

  function start() {
    setDetail({ state: 'loading' })
    // A new object each time, so Start also works again for the same service.
    setStarted((previous) => ({ service: chosen, attempt: (previous?.attempt ?? 0) + 1 }))
  }

  return (
    <div className="runbook-run">
      <h3>{CANT_REACH.title}</h3>
      <p className="runbook-note">{CANT_REACH.summary}</p>
      {services.state === 'error' && (
        <LoadError what="services" message={services.message} onRetry={services.retry} />
      )}
      <label htmlFor="runbook-service">Service</label>
      <select
        id="runbook-service"
        value={chosen}
        onChange={(event) => {
          setServiceId(event.target.value)
          setStarted(null)
          setDetail({ state: 'idle' })
        }}
        disabled={list.length === 0}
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
      </select>{' '}
      <button type="button" disabled={chosen === ''} onClick={start}>
        Start
      </button>
      {detail.state === 'loading' && <p className="runbook-note">Loading service…</p>}
      {detail.state === 'error' && (
        <p role="alert" className="runbook-note">
          Could not load the service: {detail.message}
        </p>
      )}
      {detail.state === 'ready' && started !== null && (
        <p className="runbook-note">Walking the chain for {detail.detail.name}.</p>
      )}
      {/* Without the topology, steps would be skipped as "not in inventory". */}
      {detail.state === 'ready' && topology.state === 'loading' && (
        <p className="runbook-note">Loading topology…</p>
      )}
      {detail.state === 'ready' && topology.state === 'error' && (
        <LoadError what="topology" message={topology.message} onRetry={topology.retry} />
      )}
      {detail.state === 'ready' && started !== null && topology.state === 'ready' && (
        <Walk
          key={`${started.service}-${started.attempt}-${mode}`}
          steps={buildSteps(detail.detail, topology.data, list)}
        />
      )}
    </div>
  )
}

/** The runbooks page: the built-in "Can't reach a service" plus the sample list. */
export function RunbooksPage() {
  const { result } = useFeatureData(getRunbooks)
  const others = result?.data ?? []
  return (
    <div className="runbooks">
      <section aria-labelledby="runbook-list-title">
        <h3 id="runbook-list-title">Available runbooks</h3>
        <ul className="runbook-list">
          <li>
            <strong>{CANT_REACH.title}</strong>
            <span className="runbook-note"> {CANT_REACH.summary}</span>
          </li>
          {others.map((runbook) => (
            <li key={runbook.id}>
              <strong>{runbook.title}</strong>
              <span className="runbook-note"> {runbook.summary}</span>
            </li>
          ))}
        </ul>
        {result !== null && others.length === 0 && (
          <p className="runbook-note">No other runbooks yet.</p>
        )}
        <TodoBadge needs="/api/runbooks" id="runbooks-list" />
      </section>
      <CantReachRunbook />
    </div>
  )
}
