import { useState } from 'react'

import { LoadError } from '../app/LoadError'
import { TodoBadge } from '../app/TodoBadge'
import { getLogs } from '../data'
import type { LogSeverity } from '../data/types'
import { useFeatureData } from '../data/useFeatureData'
import './logs.css'

/** The most rows the table shows. */
export const MAX_ROWS = 200

const SEVERITIES: readonly LogSeverity[] = ['debug', 'info', 'warning', 'error']

/** Log search. Sample lines in demo mode; an empty state in live mode. */
export function LogsPage() {
  const { result, error, retry } = useFeatureData(getLogs)
  const [service, setService] = useState('')
  const [severity, setSeverity] = useState('')
  const [text, setText] = useState('')

  const all = result?.data ?? []
  const services = [...new Set(all.map((line) => line.service))].sort()
  const needle = text.trim().toLowerCase()
  const matches = all.filter(
    (line) =>
      (service === '' || line.service === service) &&
      (severity === '' || line.severity === severity) &&
      (needle === '' || line.message.toLowerCase().includes(needle)),
  )
  const shown = matches.slice(0, MAX_ROWS)

  return (
    <div className="logs">
      <TodoBadge needs="/api/logs (roadmap Phase 3)" id="logs-feed" />
      <div className="logs-filters">
        <label htmlFor="logs-service">Service</label>
        <select id="logs-service" value={service} onChange={(event) => setService(event.target.value)}>
          <option value="">All</option>
          {services.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        <label htmlFor="logs-severity">Severity</label>
        <select
          id="logs-severity"
          value={severity}
          onChange={(event) => setSeverity(event.target.value)}
        >
          <option value="">All</option>
          {SEVERITIES.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        <label htmlFor="logs-text">Text</label>
        <input id="logs-text" type="search" value={text} onChange={(event) => setText(event.target.value)} />
      </div>
      {error !== null && <LoadError what="logs" message={error} onRetry={retry} />}
      {result === null && error === null && <p className="logs-note">Loading logs…</p>}
      {result !== null && all.length === 0 && <p className="logs-note">No log data yet.</p>}
      {/* Always mounted, so a screen reader hears the count change while filtering. */}
      <p className="logs-note" role="status">
        {all.length > 0 &&
          (matches.length === 0
            ? 'No lines match.'
            : `Showing ${shown.length} of ${matches.length} lines, newest first.`)}
      </p>
      {shown.length > 0 && (
        <div className="logs-scroll">
          <table className="logs-table">
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Severity</th>
                <th scope="col">Service</th>
                <th scope="col">Host</th>
                <th scope="col">Source</th>
                <th scope="col">Message</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((line) => (
                <tr key={line.id}>
                  <td>{line.time}</td>
                  <td data-severity={line.severity}>{line.severity}</td>
                  <td>{line.service}</td>
                  <td>{line.host}</td>
                  <td>{line.source}</td>
                  <td>{line.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
