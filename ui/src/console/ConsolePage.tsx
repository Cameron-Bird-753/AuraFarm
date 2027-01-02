import { useRef, useState } from 'react'

import type { ServiceSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { LoadError } from '../app/LoadError'
import { TodoBadge } from '../app/TodoBadge'
import { useWriteLimit, WriteLimit } from '../auth/limits'
import { createCase, runCheck } from '../data'
import type { CheckKind } from '../data/types'
import { useHubMode } from '../data/useHubMode'
import { ChatPanel } from './ChatPanel'
import { canRun, CHECK_BUTTONS, checkLabel, copyLine, type TimelineEntry } from './checks'
import './console.css'

/** The most checks that one case holds (the limit of the hub). */
const CASE_CHECKS = 50

type SaveState = { state: 'idle' | 'saving' } | { state: 'saved'; id: number; service: string } | { state: 'error'; message: string }

/**
 * The troubleshooting console: manual checks, a timeline of every check run,
 * and the chat panel (not built yet). Checks run on the hub against inventory
 * targets; the timeline is kept in memory until it is saved as a case.
 */
export function ConsolePage() {
  const mode = useHubMode()
  // A new mode (health arrives, or changes) starts with an empty timeline.
  return <ConsoleBody key={mode} />
}

function ConsoleBody() {
  const canWrite = useWriteLimit() === null
  const services = useApi<ServiceSummary[]>('/api/services')
  const [selected, setSelected] = useState('')
  const [portText, setPortText] = useState('')
  const [entries, setEntries] = useState<TimelineEntry[]>([])
  const [failure, setFailure] = useState<string | null>(null)
  const [save, setSave] = useState<SaveState>({ state: 'idle' })
  const [savedEntries, setSavedEntries] = useState<ReadonlySet<number>>(new Set())
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set())
  const [copied, setCopied] = useState<{ id: number; text: string } | null>(null)
  const nextId = useRef(1)

  const targets = services.state === 'ready' ? services.data : []
  const target = targets.find((item) => item.id === selected) ?? targets[0]
  const ports = target?.ports ?? []
  const port = ports.find((item) => String(item) === portText) ?? ports[0]
  const saveable =
    target === undefined
      ? []
      : entries.filter((entry) => entry.service === target.id && entry.result !== null)

  function start(kind: CheckKind, service: string, name: string, chosen: number | undefined) {
    const same = (entry: TimelineEntry) =>
      entry.kind === kind && entry.service === service && entry.port === chosen
    if (entries.some((entry) => entry.result === null && same(entry))) {
      return // a double click
    }
    const id = nextId.current
    nextId.current += 1
    const entry: TimelineEntry = {
      id,
      kind,
      service,
      port: chosen,
      target: name,
      startedAt: new Date().toISOString(),
      result: null,
    }
    setFailure(null)
    setEntries((current) => [entry, ...current])
    runCheck(service, kind, chosen)
      .then(({ data }) => {
        setEntries((current) =>
          current.map((item) => (item.id === id ? { ...item, result: data } : item)),
        )
      })
      .catch((error: unknown) => {
        setEntries((current) => current.filter((item) => item.id !== id))
        setFailure(error instanceof Error ? error.message : String(error))
      })
  }

  function onCheck(kind: CheckKind) {
    if (target === undefined) {
      return
    }
    const chosen = kind === 'port' ? port : undefined
    const name = chosen === undefined ? target.name : `${target.name}:${chosen}`
    start(kind, target.id, name, chosen)
  }

  function saveAsCase() {
    if (target === undefined) {
      return
    }
    setSave({ state: 'saving' })
    const service = target.id
    // All of them, or what is not saved yet when that is more than a case holds.
    const wanted =
      saveable.length <= CASE_CHECKS
        ? saveable
        : saveable.filter((entry) => !savedEntries.has(entry.id)).slice(0, CASE_CHECKS)
    const ids = wanted.map((entry) => entry.id)
    createCase({
      title: `Console checks: ${target.name}`.slice(0, 200),
      service: target.id,
      // Oldest first.
      checks: [...wanted].reverse().map((entry) => copyLine(entry).slice(0, 1000)),
    })
      .then((created) => {
        setSavedEntries((current) => new Set([...current, ...ids]))
        setSave({ state: 'saved', id: created.id, service })
      })
      .catch((error: unknown) =>
        setSave({ state: 'error', message: error instanceof Error ? error.message : String(error) }),
      )
  }

  function toggleDetails(id: number) {
    setOpen((current) => {
      const next = new Set(current)
      if (next.has(id)) {
        next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }

  function copy(entry: TimelineEntry) {
    const say = (text: string) =>
      setCopied((current) => (current?.id === entry.id ? { id: entry.id, text } : current))
    // Empty first, so that a second Copy is announced too.
    setCopied({ id: entry.id, text: '' })
    // Without https or localhost a browser has no clipboard.
    const written =
      navigator.clipboard?.writeText(copyLine(entry)) ?? Promise.reject(new Error('no clipboard'))
    written.then(
      () => say('Copied'),
      () => say('Could not copy'),
    )
  }

  return (
    <div className="console">
      <section className="console-col" aria-labelledby="console-checks-title">
        <h3 id="console-checks-title">Manual checks</h3>
        {services.state === 'error' && (
          <LoadError what="services" message={services.message} onRetry={services.retry} />
        )}
        <label htmlFor="console-target">Target</label>
        <select
          id="console-target"
          value={target?.id ?? ''}
          onChange={(event) => setSelected(event.target.value)}
          disabled={targets.length === 0}
        >
          {targets.length === 0 && (
            <option value="">{services.state === 'loading' ? 'Loading…' : 'No targets'}</option>
          )}
          {targets.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <label htmlFor="console-port">Port (for the Port check)</label>
        <select
          id="console-port"
          value={port ?? ''}
          onChange={(event) => setPortText(event.target.value)}
          disabled={ports.length === 0}
        >
          {ports.length === 0 && <option value="">No port in the inventory</option>}
          {ports.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
        <WriteLimit />
        <div className="console-buttons">
          {CHECK_BUTTONS.map((button) => (
            <button
              key={button.kind}
              type="button"
              disabled={!canWrite || target === undefined || !canRun(button.kind, target)}
              onClick={() => onCheck(button.kind)}
            >
              {button.label}
            </button>
          ))}
        </div>
        <TodoBadge needs="raw sockets or a subprocess" id="console-checks" />
        {failure !== null && (
          <p className="console-note" role="alert">
            Check not run: {failure}
          </p>
        )}
      </section>

      <section className="console-col" aria-labelledby="console-timeline-title">
        <h3 id="console-timeline-title">Timeline</h3>
        <div className="console-buttons">
          <button type="button" disabled={entries.length === 0} onClick={() => setEntries([])}>
            Clear
          </button>
          <button
            type="button"
            disabled={
              !canWrite ||
              save.state === 'saving' ||
              saveable.every((entry) => savedEntries.has(entry.id))
            }
            onClick={saveAsCase}
          >
            Save as case
          </button>
        </div>
        {save.state === 'saved' && save.service === target?.id && (
          <p className="console-note" role="status">
            Saved as case {save.id}. <a href="#/cases">Open Cases</a>
          </p>
        )}
        {save.state === 'error' && (
          <p className="console-note" role="alert">
            Could not save the case: {save.message}
          </p>
        )}
        {entries.length === 0 && <p className="console-note">No checks yet.</p>}
        <ol className="console-timeline">
          {entries.map((entry) => (
            <li key={entry.id} className="console-card">
              <p className="console-card-title">
                {checkLabel(entry.kind)} · {entry.target}{' '}
                {entry.result === null ? (
                  <span className="pill" data-outcome="running">
                    running
                  </span>
                ) : (
                  <span className="pill" data-outcome={entry.result.outcome}>
                    {entry.result.outcome}
                  </span>
                )}
              </p>
              <div className="console-note console-card-meta">
                <span>
                  {entry.result !== null && `${entry.result.durationMs} ms · `}
                  {new Date(entry.startedAt).toLocaleTimeString()}
                </span>
                <span role="status">{copied?.id === entry.id && copied.text}</span>
              </div>
              <p>{entry.result?.detail}</p>
              <div className="console-buttons">
                <button
                  type="button"
                  disabled={!canWrite || entry.result === null}
                  onClick={() => start(entry.kind, entry.service, entry.target, entry.port)}
                >
                  Re-run
                </button>
                <button
                  type="button"
                  aria-expanded={open.has(entry.id)}
                  onClick={() => toggleDetails(entry.id)}
                >
                  Details
                </button>
                <button type="button" onClick={() => copy(entry)}>
                  Copy
                </button>
              </div>
              {open.has(entry.id) && (
                <dl className="console-details">
                  <dt>Check</dt>
                  <dd>{checkLabel(entry.kind)}</dd>
                  <dt>Target</dt>
                  <dd>{entry.target}</dd>
                  <dt>Started</dt>
                  <dd>{entry.startedAt}</dd>
                  <dt>Result</dt>
                  <dd>{entry.result?.outcome ?? 'running'}</dd>
                  <dt>Detail</dt>
                  <dd>{entry.result?.detail ?? ''}</dd>
                </dl>
              )}
            </li>
          ))}
        </ol>
      </section>

      <ChatPanel />
    </div>
  )
}
