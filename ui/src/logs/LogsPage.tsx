import { useEffect, useRef } from 'react'

import { LoadError } from '../app/LoadError'
import { useDeclareSample } from '../app/SampleData'
import { useWriteLimit, WriteLimit } from '../auth/limits'
import { isFiltered, NO_FILTERS, useLogFilters } from './filters'
import { LogFilterBar } from './LogFilterBar'
import { LogGroupList } from './LogGroupList'
import { LogLines } from './LogLines'
import { ReceiverNote } from './ReceiverNote'
import { MAX_LINES, REFRESH_MS, useLogFeed } from './useLogFeed'
import './logs.css'

const PAUSED_TEXT = {
  asked: 'Paused.',
  older: 'Paused while you read older lines. Resume goes back to the newest.',
}

/** Log lines of the whole lab, for admins: who else may read them is the hub's decision. */
export function LogsPage() {
  // Nothing is asked for a viewer: the hub would refuse it.
  return useWriteLimit() === 'viewer' ? <WriteLimit /> : <Logs />
}

function Logs() {
  const [filters, change] = useLogFilters()
  const feed = useLogFeed(filters)
  const { answer, status, error, busy, paused } = feed
  const lines = answer?.lines ?? []
  const groups = answer?.groups?.groups ?? []
  const count = answer?.groups ? groups.length : lines.length
  // The old lines stay while new filters load, so the page does not jump.
  const current = answer?.filters === filters
  const filtered = isFiltered(filters)
  useDeclareSample([...lines, ...groups].some((item) => item.source === 'demo'))

  const older = useRef<HTMLButtonElement>(null)
  const end = useRef<HTMLParagraphElement>(null)
  const pressedOlder = useRef(false)
  const atEnd = answer?.groups === null && answer.next === null && lines.length > 0
  useEffect(() => {
    // The button that was pressed is gone: go on where it was.
    if (atEnd && pressedOlder.current && document.activeElement === document.body) {
      end.current?.focus()
    }
    if (busy === null) {
      pressedOlder.current = false
    }
  }, [atEnd, busy])

  function summary(): string {
    if (answer === null) {
      return error === null ? 'Loading logs…' : ''
    }
    if (!current) {
      return 'Searching…'
    }
    if (count === 0) {
      return filtered ? 'No lines match these filters.' : 'No lines yet.'
    }
    if (answer.groups) {
      return answer.groups.more
        ? `The ${count} largest groups of similar lines.`
        : `${count} ${count === 1 ? 'group' : 'groups'} of similar lines, largest first.`
    }
    return `Showing ${count} ${count === 1 ? 'line' : 'lines'}, newest first.`
  }

  return (
    <div className="logs">
      {status !== null && <ReceiverNote status={status} />}
      {status === null && answer !== null && busy === null && (
        <p className="logs-note">The state of the syslog receiver could not be read.</p>
      )}
      <LogFilterBar filters={filters} status={status} onChange={change} />
      <div className="logs-toolbar">
        <div className="logs-views" role="group" aria-label="View">
          <button
            type="button"
            aria-pressed={filters.view === 'lines'}
            onClick={() => change({ view: 'lines' })}
          >
            Lines
          </button>
          <button
            type="button"
            aria-pressed={filters.view === 'groups'}
            onClick={() => change({ view: 'groups' })}
          >
            Similar lines
          </button>
        </div>
        {/* One button with two names, so the keyboard stays on it. */}
        <button type="button" onClick={paused === false ? feed.pause : feed.resume}>
          {paused === false ? 'Pause' : 'Resume'}
        </button>
        <span className="logs-note">
          {paused === false
            ? `Reads again every ${REFRESH_MS / 1000} seconds.`
            : PAUSED_TEXT[paused]}
        </span>
        {/* Always there, so that it does not vanish under the finger that pressed it. */}
        <button
          type="button"
          disabled={!filtered}
          onClick={() => change({ ...NO_FILTERS, view: filters.view })}
        >
          Clear filters
        </button>
      </div>
      {error !== null && (
        <>
          <LoadError what="logs" message={error} onRetry={() => void feed.load()} />
          {answer !== null && <p className="logs-note">The lines below are from before that.</p>}
        </>
      )}
      <div className="logs-toolbar">
        <p className="logs-note" role="status">
          {summary()}
        </p>
        {answer?.groups === null && answer.next !== null && (
          <button type="button" className="logs-skip" onClick={() => older.current?.focus()}>
            Skip the list
          </button>
        )}
      </div>
      <div aria-busy={!current} className={current ? undefined : 'logs-old'}>
        {answer?.groups ? <LogGroupList groups={groups} /> : lines.length > 0 && <LogLines lines={lines} />}
      </div>
      {feed.olderError !== null && (
        <p role="alert" className="logs-bad">
          Could not load older lines: {feed.olderError}
        </p>
      )}
      {answer?.groups === null &&
        answer.next !== null &&
        (lines.length < MAX_LINES ? (
          <button
            ref={older}
            type="button"
            className="logs-older"
            disabled={!current}
            aria-disabled={busy === 'older'}
            onClick={() => {
              if (busy !== 'older') {
                pressedOlder.current = true
                feed.loadOlder()
              }
            }}
          >
            {busy === 'older' ? 'Loading older lines…' : 'Load older'}
          </button>
        ) : (
          <p className="logs-note">
            {MAX_LINES.toLocaleString()} lines are the most this page shows. Choose a time range to
            see older ones.
          </p>
        ))}
      {atEnd && (
        <p ref={end} tabIndex={-1} className="logs-note">
          No older lines.
        </p>
      )}
    </div>
  )
}
