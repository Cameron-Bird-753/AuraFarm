import { useRef, useState } from 'react'

import { useDeclareSample } from '../app/SampleData'
import { TodoBadge } from '../app/TodoBadge'
import { runCheck } from '../data'
import type { CheckKind } from '../data/types'
import { useHubMode } from '../data/useHubMode'
import { ChatPanel } from './ChatPanel'
import { CHECK_BUTTONS, checkLabel, copyLine, parsePort, type TimelineEntry } from './checks'
import { useTargets, type Target } from './useTargets'
import './console.css'

/**
 * The troubleshooting console: manual checks, a timeline of every check run,
 * and the chat panel (not built yet). Everything is read-only; the timeline is
 * kept in memory only.
 */
export function ConsolePage() {
  const mode = useHubMode()
  // A new mode (health arrives, or changes) starts with an empty timeline.
  return <ConsoleBody key={mode} />
}

function ConsoleBody() {
  const mode = useHubMode()
  const { targets, loading, error } = useTargets()
  const [selected, setSelected] = useState('')
  const [portText, setPortText] = useState('443')
  const [portError, setPortError] = useState<string | null>(null)
  const [entries, setEntries] = useState<TimelineEntry[]>([])
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set())
  const nextId = useRef(1)
  const live = mode === 'live'

  useDeclareSample(mode === 'demo' && entries.some((entry) => entry.result !== null))

  const target = targets.find((item) => item.value === selected) ?? targets[0]

  function start(kind: CheckKind, name: string) {
    const id = nextId.current
    nextId.current += 1
    const entry: TimelineEntry = {
      id,
      kind,
      target: name,
      startedAt: new Date().toISOString(),
      result: null,
    }
    setEntries((current) => [entry, ...current])
    runCheck(mode, kind, name)
      .then(({ data }) => {
        setEntries((current) =>
          current.map((item) => (item.id === id ? { ...item, result: data } : item)),
        )
      })
      .catch(() => {
        setEntries((current) => current.filter((item) => item.id !== id))
      })
  }

  function onCheck(kind: CheckKind) {
    if (target === undefined) {
      return
    }
    if (kind === 'port') {
      const port = parsePort(portText)
      if (port === null) {
        setPortError('Enter a port number from 1 to 65535.')
        return
      }
      setPortError(null)
      start(kind, `${target.label}:${port}`)
      return
    }
    start(kind, target.label)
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
    navigator.clipboard?.writeText(copyLine(entry)).catch(() => undefined)
  }

  const groups: Target['group'][] = ['Services', 'Hosts']

  return (
    <div className="console">
      <section className="console-col" aria-labelledby="console-checks-title">
        <h3 id="console-checks-title">Manual checks</h3>
        {live && <TodoBadge needs="/api/checks" id="console-checks" />}
        {error !== null && (
          <p className="console-note" role="alert">
            Could not load targets: {error}
          </p>
        )}
        <label htmlFor="console-target">Target</label>
        <select
          id="console-target"
          value={target?.value ?? ''}
          onChange={(event) => setSelected(event.target.value)}
          disabled={targets.length === 0}
        >
          {targets.length === 0 && <option value="">{loading ? 'Loading…' : 'No targets'}</option>}
          {groups.map((group) => (
            <optgroup key={group} label={group}>
              {targets
                .filter((item) => item.group === group)
                .map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        <label htmlFor="console-port">Port number (for the Port check)</label>
        <input
          id="console-port"
          type="text"
          inputMode="numeric"
          value={portText}
          onChange={(event) => setPortText(event.target.value)}
          aria-invalid={portError !== null}
          aria-describedby={portError !== null ? 'console-port-error' : undefined}
        />
        {portError !== null && (
          <p id="console-port-error" className="console-note" role="alert">
            {portError}
          </p>
        )}
        <div className="console-buttons">
          {CHECK_BUTTONS.map((button) => (
            <button
              key={button.kind}
              type="button"
              disabled={live || target === undefined}
              onClick={() => onCheck(button.kind)}
            >
              {button.label}
            </button>
          ))}
        </div>
      </section>

      <section className="console-col" aria-labelledby="console-timeline-title">
        <h3 id="console-timeline-title">Timeline</h3>
        <button type="button" disabled={entries.length === 0} onClick={() => setEntries([])}>
          Clear
        </button>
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
              <p className="console-note">
                {entry.result !== null && `${entry.result.durationMs} ms · `}
                {new Date(entry.startedAt).toLocaleTimeString()}
              </p>
              <p>{entry.result?.detail}</p>
              <div className="console-buttons">
                <button
                  type="button"
                  disabled={live || entry.result === null}
                  onClick={() => start(entry.kind, entry.target)}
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
