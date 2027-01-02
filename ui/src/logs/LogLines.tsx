import { memo, useState } from 'react'

import type { LogLine } from '../data/logs'
import { formatClaimed, formatTime, origin, SOURCE_TEXT } from './format'

/** Everything about one line that the list has no room for. */
function LineDetails({ line }: { line: LogLine }) {
  return (
    <dl className="logs-details">
      <dt>Received</dt>
      <dd>{formatTime(line.received_at)}</dd>
      {line.claimed_at !== null && (
        <>
          <dt>Time in the line</dt>
          <dd>{formatClaimed(line.claimed_at)}</dd>
        </>
      )}
      <dt>Source</dt>
      <dd>{SOURCE_TEXT[line.source]}</dd>
      {line.sender !== null && (
        <>
          <dt>Sender</dt>
          <dd>{line.sender}</dd>
        </>
      )}
      {line.claimed_host !== null && (
        <>
          <dt>Host name in the line</dt>
          <dd>{line.claimed_host}</dd>
        </>
      )}
      <dt>Host</dt>
      <dd>{line.host ?? 'not known in the inventory'}</dd>
      <dt>Service</dt>
      <dd>
        {line.service === null ? (
          'not known in the inventory'
        ) : (
          <a href={`#/service/${encodeURIComponent(line.service)}`}>{line.service}</a>
        )}
      </dd>
      {line.app !== null && (
        <>
          <dt>Program</dt>
          <dd>{line.app}</dd>
        </>
      )}
    </dl>
  )
}

const Line = memo(function Line({ line }: { line: LogLine }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="logs-line">
      <time className="logs-time" dateTime={line.received_at}>
        {formatTime(line.received_at)}
      </time>
      <span className="logs-severity" data-severity={line.severity}>
        {line.severity}
      </span>
      <span className="logs-origin">
        {origin(line)}
        {line.source === 'demo' && <span className="logs-demo">demo</span>}
      </span>
      <span className="logs-text">{line.text === '' ? '(empty line)' : line.text}</span>
      <button
        type="button"
        className="logs-more"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        Details
      </button>
      {open && <LineDetails line={line} />}
    </li>
  )
})

/** Lines, newest first. The text comes from the network: plain text only. */
export function LogLines({ lines }: { lines: readonly LogLine[] }) {
  return (
    <ol className="logs-list" aria-label="Log lines">
      {lines.map((line) => (
        <Line key={line.id} line={line} />
      ))}
    </ol>
  )
}
