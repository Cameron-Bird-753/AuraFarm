import { useState } from 'react'

import { PAGE_MS } from '../api/refresh'
import { useApi } from '../api/useApi'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { dateTime, durationText } from './format'
import { NotRead, ServiceLinks } from './parts'
import type { Change, Changes, ChangeResult, GuestRef, ServiceRef } from './types'
import './backups.css'

const KINDS: ReadonlyMap<string, string> = new Map([
  ['start', 'Start'],
  ['stop', 'Stop'],
  ['restart', 'Restart'],
  ['migrate', 'Migration'],
  ['snapshot', 'Snapshot'],
  ['backup', 'Backup'],
  ['restore', 'Restore'],
  ['create', 'New guest'],
  ['delete', 'Guest deleted'],
  ['change', 'Settings changed'],
  ['other', 'Other'],
])

/** Tasks whose kind alone would say the wrong thing. */
const TASKS: ReadonlyMap<string, string> = new Map([
  ['qmdelsnapshot', 'Snapshot deleted'],
  ['vzdelsnapshot', 'Snapshot deleted'],
  ['qmrollback', 'Back to a snapshot'],
  ['vzrollback', 'Back to a snapshot'],
  ['startall', 'Start of all guests'],
  ['stopall', 'Stop of all guests'],
  ['migrateall', 'Migration of all guests'],
  ['aptupdate', 'Package list update'],
])

const RESULTS: Record<ChangeResult, string> = {
  ok: 'OK',
  warning: 'Warning',
  failed: 'Failed',
  running: 'Running',
  unknown: 'Not known',
}

/** One line of the timeline. */
interface Row {
  id: string
  title: string
  kind: string
  place: string
  guest: GuestRef | null
  services: ServiceRef[]
  started_at: string
  ended_at: string | null
  result: ChangeResult
  detail: string | null
  runs: Change['runs']
}

function title(change: Change): string {
  const known = TASKS.get(change.task)
  if (known !== undefined) {
    return known
  }
  if (change.kind === 'backup' && change.guest === null) {
    return 'Backup job'
  }
  return change.kind === 'other' ? `Task ${change.task}` : (KINDS.get(change.kind) ?? change.task)
}

/**
 * The lines to show. For one guest, a backup job shows what it did to that guest:
 * the job can fail because of another one.
 */
function rows(changes: Change[], guest: string | null): Row[] {
  return changes.flatMap((change) => {
    const row: Row = { ...change, title: title(change), place: change.node }
    if (guest === null || change.guest?.id === guest) {
      return [row]
    }
    return change.runs
      .filter((run) => run.guest.id === guest)
      .map((run, index) => ({ ...row, ...run, id: `${change.id} ${index}`, title: 'Backup', runs: [] }))
  })
}

function failed(row: Row): boolean {
  return row.result === 'failed' || row.runs.some((run) => run.result === 'failed')
}

function guestsOf(changes: Change[]): [string, string][] {
  const found = new Map<string, string>()
  for (const change of changes) {
    for (const guest of [change.guest, ...change.runs.map((run) => run.guest)]) {
      if (guest !== null && guest.id !== null) {
        found.set(guest.id, guest.name)
      }
    }
  }
  return [...found].sort((a, b) => a[1].localeCompare(b[1]) || a[0].localeCompare(b[0]))
}

function byDay(list: Row[]): [string, Row[]][] {
  const days = new Map<string, Row[]>()
  for (const row of list) {
    const day = new Date(row.started_at).toLocaleDateString([], { dateStyle: 'full' })
    days.set(day, [...(days.get(day) ?? []), row])
  }
  return [...days]
}

function Result({ result }: { result: ChangeResult }) {
  return (
    <span className="backups-state" data-state={result}>
      {RESULTS[result] ?? result}
    </span>
  )
}

/** A guest that still exists links to its own changes. */
function GuestName({ guest }: { guest: GuestRef }) {
  return guest.id === null ? (
    guest.name
  ) : (
    <a href={`#/changes/${encodeURIComponent(guest.id)}`}>{guest.name}</a>
  )
}

function Line({ row }: { row: Row }) {
  return (
    <li className="changes-line">
      <time dateTime={row.started_at}>
        {new Date(row.started_at).toLocaleTimeString([], { timeStyle: 'short' })}
      </time>
      <div className="changes-what">
        <p>
          <strong>{row.title}</strong>
          {row.guest !== null && (
            <>
              {' '}
              <GuestName guest={row.guest} />
            </>
          )}{' '}
          <Result result={row.result} /> <ServiceLinks services={row.services} />
        </p>
        <p className="backups-sub">
          on {row.place}
          {row.ended_at !== null && `, took ${durationText(row.started_at, row.ended_at)}`}
          {row.detail !== null && `: ${row.detail}`}
        </p>
        {row.runs.length > 0 && (
          <ul className="changes-runs">
            {row.runs.map((run, index) => (
              <li key={index}>
                <GuestName guest={run.guest} /> <Result result={run.result} />{' '}
                <ServiceLinks services={run.services} />
                {run.detail !== null && ` ${run.detail}`}
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}

function Timeline({ data, guest }: { data: Changes; guest: string | null }) {
  const [kind, setKind] = useState('')
  const [onlyFailed, setOnlyFailed] = useState(false)
  const guests = guestsOf(data.changes)
  const kinds = [...KINDS].filter(([key]) => data.changes.some((change) => change.kind === key))
  const shown = rows(data.changes, guest).filter(
    (row) => (kind === '' || row.kind === kind) && (!onlyFailed || failed(row)),
  )
  const unread = data.errors.length > 0 || data.gaps.length > 0

  return (
    <div className="backups">
      <div className="backups-filters">
        <label htmlFor="changes-guest">Guest</label>
        <select
          id="changes-guest"
          value={guest ?? ''}
          onChange={(event) => {
            const id = event.target.value
            window.location.hash = id === '' ? '#/changes' : `#/changes/${encodeURIComponent(id)}`
          }}
        >
          <option value="">Whole lab</option>
          {guest !== null && !guests.some(([id]) => id === guest) && (
            <option value={guest}>{guest}</option>
          )}
          {guests.map(([id, name]) => (
            <option key={id} value={id}>
              {guests.some((other) => other[1] === name && other[0] !== id) ? `${name} (${id})` : name}
            </option>
          ))}
        </select>
        <label htmlFor="changes-kind">Kind</label>
        <select id="changes-kind" value={kind} onChange={(event) => setKind(event.target.value)}>
          <option value="">All</option>
          {kinds.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={onlyFailed}
            onChange={(event) => setOnlyFailed(event.target.checked)}
          />{' '}
          Only failures
        </label>
      </div>
      <p className="page-note" role="status">
        {shown.length === 0
          ? unread
            ? 'Nothing to show, but not everything could be read.'
            : 'No changes match.'
          : `${shown.length} ${shown.length === 1 ? 'change' : 'changes'}, newest first.`}
        {data.total > data.changes.length &&
          ` Only the newest ${data.changes.length} of ${data.total} were loaded.`}{' '}
        Times are in your time zone ({Intl.DateTimeFormat().resolvedOptions().timeZone}).
      </p>
      {byDay(shown).map(([day, list]) => (
        <section key={day}>
          <h3>{day}</h3>
          <ul className="changes-day">
            {list.map((row) => (
              <Line key={row.id} row={row} />
            ))}
          </ul>
        </section>
      ))}
      <NotRead errors={data.errors} gaps={data.gaps} />
      {data.history.length > 0 && (
        <section aria-labelledby="changes-history-title">
          <h3 id="changes-history-title">How far back this goes</h3>
          <ul className="backups-gaps">
            {data.history.map(({ instance, from }) => (
              <li key={instance}>
                <strong>{instance}</strong>:{' '}
                {from === null ? 'not known, tasks can be missing' : `since ${dateTime(from)}`}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

/** What happened in the lab, from `GET /api/changes`, for everything or one guest. */
export function ChangesPage({ guest }: { guest: string | null }) {
  const load = useApi<Changes>('/api/changes', PAGE_MS)
  if (load.state === 'loading') {
    return <p className="page-note">Loading changes…</p>
  }
  if (load.state === 'error') {
    return <LoadError what="changes" message={load.message} onRetry={load.retry} />
  }
  return (
    <>
      <OldData of={[load.old]} />
      <Timeline data={load.data} guest={guest} />
    </>
  )
}
