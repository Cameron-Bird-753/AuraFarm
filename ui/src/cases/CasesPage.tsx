import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'

import { PAGE_MS } from '../api/refresh'
import type { ServiceSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { LoadError } from '../app/LoadError'
import { OldData } from '../app/OldData'
import { useWriteLimit, WriteLimit } from '../auth/limits'
import { createCase, getCases, updateCase } from '../data'
import type { CaseFields, CaseQuery, CaseRecord, DataResult, HubMode } from '../data/types'
import { useFeatureData } from '../data/useFeatureData'
import './cases.css'

const EMPTY: CaseFields = {
  title: '',
  service: '',
  status: 'open',
  symptoms: '',
  root_cause: '',
  resolution: '',
  checks: [],
}

const TEXTS = [
  { key: 'symptoms', label: 'Symptoms' },
  { key: 'root_cause', label: 'Root cause' },
  { key: 'resolution', label: 'Resolution' },
] as const

function formatTime(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString()
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

/** The fields of `next` that differ from `previous`. */
function changed(previous: CaseRecord, next: CaseFields): Partial<CaseFields> {
  return Object.fromEntries(
    Object.entries(next).filter(
      ([key, value]) =>
        JSON.stringify(value) !== JSON.stringify(previous[key as keyof CaseFields]),
    ),
  )
}

/** Whether two readings of a case differ in a field that the form can change. */
function differ(left: CaseRecord, right: CaseRecord): boolean {
  return (Object.keys(EMPTY) as (keyof CaseFields)[]).some(
    (key) => JSON.stringify(left[key]) !== JSON.stringify(right[key]),
  )
}

/** The form for a new case (`existing` null) or an edit. */
function CaseForm({
  existing,
  changedElsewhere = false,
  onSaved,
  onCancel,
}: {
  existing: CaseRecord | null
  /** The case has other fields now than when the form was opened. */
  changedElsewhere?: boolean
  onSaved: (saved: CaseRecord) => void
  onCancel: () => void
}) {
  const services = useApi<ServiceSummary[]>('/api/services')
  const list = services.state === 'ready' ? services.data : []
  const [fields, setFields] = useState<CaseFields>(existing ?? EMPTY)
  const [checksText, setChecksText] = useState((existing?.checks ?? []).join('\n'))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const service = fields.service !== '' ? fields.service : (list[0]?.id ?? '')

  function set<K extends keyof CaseFields>(key: K, value: CaseFields[K]) {
    setFields((current) => ({ ...current, [key]: value }))
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    // Only the editable fields: the hub refuses unknown ones such as `id`.
    const body: CaseFields = {
      title: fields.title,
      service,
      status: fields.status,
      symptoms: fields.symptoms,
      root_cause: fields.root_cause,
      resolution: fields.resolution,
      checks: checksText.split('\n').filter((line) => line.trim() !== ''),
    }
    if (body.checks.length > 50 || body.checks.some((line) => line.length > 1000)) {
      setError('at most 50 check lines of 1000 characters each')
      return
    }
    setBusy(true)
    setError(null)
    // An edit sends only what changed, so it cannot undo a change made elsewhere.
    const request =
      existing === null ? createCase(body) : updateCase(existing.id, changed(existing, body))
    request.then(onSaved).catch((failure: unknown) => {
      setError(errorText(failure))
      setBusy(false)
    })
  }

  return (
    <form className="cases-form" onSubmit={submit}>
      <h3>{existing === null ? 'New case' : 'Edit case'}</h3>
      {changedElsewhere && (
        <p className="cases-note" role="status">
          This case was changed somewhere else meanwhile. Save replaces only the fields that you
          change here; Cancel shows the case as it is now.
        </p>
      )}
      <label htmlFor="case-title">Title</label>
      <input
        id="case-title"
        type="text"
        required
        maxLength={200}
        value={fields.title}
        onChange={(event) => set('title', event.target.value)}
      />
      <label htmlFor="case-service">Service</label>
      <select
        id="case-service"
        value={service}
        onChange={(event) => set('service', event.target.value)}
      >
        {services.state === 'ready' &&
          service !== '' &&
          !list.some((item) => item.id === service) && (
            <option value={service}>{service} (not in the inventory)</option>
          )}
        {list.map((item) => (
          <option key={item.id} value={item.id}>
            {item.name}
          </option>
        ))}
      </select>
      <label htmlFor="case-status">Status</label>
      <select
        id="case-status"
        value={fields.status}
        onChange={(event) => set('status', event.target.value as CaseFields['status'])}
      >
        <option value="open">open</option>
        <option value="resolved">resolved</option>
      </select>
      {TEXTS.map(({ key, label }) => (
        <div key={key} className="cases-field">
          <label htmlFor={`case-${key}`}>{label}</label>
          <textarea
            id={`case-${key}`}
            rows={3}
            maxLength={4000}
            value={fields[key]}
            onChange={(event) => set(key, event.target.value)}
          />
        </div>
      ))}
      <label htmlFor="case-checks">Linked checks (one per line)</label>
      <textarea
        id="case-checks"
        rows={4}
        value={checksText}
        onChange={(event) => setChecksText(event.target.value)}
      />
      {services.state === 'error' && (
        <LoadError what="services" message={services.message} onRetry={services.retry} />
      )}
      {error !== null && <p role="alert">Could not save the case: {error}</p>}
      <div className="cases-toolbar">
        <button type="submit" disabled={busy || service === ''}>
          Save
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

/** One case, read-only, with Edit and Resolve or Reopen. */
function CaseDetail({
  item,
  onEdit,
  onSaved,
}: {
  item: CaseRecord
  onEdit: () => void
  onSaved: (saved: CaseRecord) => void
}) {
  const canWrite = useWriteLimit() === null
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  function toggle() {
    setBusy(true)
    setError(null)
    updateCase(item.id, { status: item.status === 'open' ? 'resolved' : 'open' })
      .then(onSaved)
      .catch((failure: unknown) => setError(errorText(failure)))
      .finally(() => setBusy(false))
  }

  return (
    <>
      <h3>{item.title}</h3>
      <dl>
        <dt>Service</dt>
        <dd>{item.service}</dd>
        <dt>Status</dt>
        <dd>{item.status}</dd>
        <dt>Opened</dt>
        <dd>{formatTime(item.opened_at)}</dd>
        {item.resolved_at !== null && (
          <>
            <dt>Resolved</dt>
            <dd>{formatTime(item.resolved_at)}</dd>
          </>
        )}
        {TEXTS.map(({ key, label }) => (
          <div key={key} className="cases-field">
            <dt>{label}</dt>
            <dd className="cases-text">{item[key] === '' ? 'None' : item[key]}</dd>
          </div>
        ))}
        <dt>Linked checks</dt>
        <dd>
          {item.checks.length === 0 ? (
            'None'
          ) : (
            <ul>
              {item.checks.map((check, index) => (
                <li key={index}>{check}</li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
      {error !== null && <p role="alert">Could not save the case: {error}</p>}
      <div className="cases-toolbar">
        <button type="button" disabled={busy || !canWrite} onClick={onEdit}>
          Edit
        </button>
        <button type="button" disabled={busy || !canWrite} onClick={toggle}>
          {item.status === 'open' ? 'Resolve' : 'Reopen'}
        </button>
      </div>
    </>
  )
}

/**
 * `item` is the case as it was when the panel opened, and `list` the list of that
 * moment: every other list was read later, so a case in it is newer than `item`.
 */
type Panel =
  | { kind: 'none' }
  | { kind: 'new' }
  /** `saved`: shown because the hub answered a save, not because of a click. */
  | { kind: 'view'; item: CaseRecord; list: CaseList; saved?: boolean }
  | { kind: 'edit'; item: CaseRecord; list: CaseList }

type CaseList = DataResult<CaseRecord[]> | null

/** Case history from `/api/cases`: search, open, edit and resolve. */
export function CasesPage() {
  const canWrite = useWriteLimit() === null
  const [query, setQuery] = useState<CaseQuery>({ text: '', status: '' })
  const [panel, setPanel] = useState<Panel>({ kind: 'none' })
  const load = useCallback((_mode: HubMode, signal: AbortSignal) => getCases(query, signal), [query])
  const { result, error, old, retry } = useFeatureData(load, PAGE_MS)
  const cases = result?.data ?? []
  const openId = panel.kind === 'view' || panel.kind === 'edit' ? panel.item.id : null
  const newer =
    (panel.kind === 'view' || panel.kind === 'edit') && result !== null && result !== panel.list
      ? { item: cases.find((item) => item.id === openId) ?? null }
      : null
  // The detail is below the whole list on a phone: go where the new content is.
  const detail = useRef<HTMLElement>(null)
  const shown = useRef(panel)
  useEffect(() => {
    if (shown.current !== panel) {
      shown.current = panel
      // A save can be answered late: only take the focus if nothing else has it.
      const focused = document.activeElement
      const elsewhere = focused !== document.body && detail.current?.contains(focused) !== true
      if (panel.kind !== 'view' || panel.saved !== true || !elsewhere) {
        detail.current?.focus()
      }
    }
  }, [panel])
  // A list that was read while a save was on its way came after the save began.
  const latest = useRef(result)
  useEffect(() => {
    latest.current = result
  }, [result])
  const filtered = query.text.trim() !== '' || query.status !== ''

  /** Show the saved case, unless the user has moved on to another one meanwhile. */
  function saved(item: CaseRecord, from: number | null) {
    // The list on screen may be from before the save, also one that came during it. So may
    // be one on its way: `retry` drops it.
    const list = latest.current
    setPanel((current) => {
      const showing = current.kind === 'view' || current.kind === 'edit' ? current.item.id : null
      return showing === from ? { kind: 'view', item, list, saved: true } : current
    })
    retry()
  }

  return (
    <div className="cases">
      <WriteLimit />
      <div className="cases-toolbar">
        <button type="button" disabled={!canWrite} onClick={() => setPanel({ kind: 'new' })}>
          New case
        </button>
        <label htmlFor="cases-search">Search</label>
        <input
          id="cases-search"
          type="search"
          maxLength={200}
          value={query.text}
          onChange={(event) => setQuery({ ...query, text: event.target.value })}
        />
        <label htmlFor="cases-status">Show</label>
        <select
          id="cases-status"
          value={query.status}
          onChange={(event) =>
            setQuery({ ...query, status: event.target.value as CaseQuery['status'] })
          }
        >
          <option value="">All</option>
          <option value="open">open</option>
          <option value="resolved">resolved</option>
        </select>
      </div>
      <OldData of={[old]} />
      {error !== null && <LoadError what="cases" message={error} onRetry={retry} />}
      {result === null && error === null && <p className="cases-note">Loading cases…</p>}
      {result !== null && cases.length === 0 && (
        <p className="cases-note">{filtered ? 'No cases match.' : 'No cases yet.'}</p>
      )}
      {cases.length === 200 && (
        <p className="cases-note">Showing the newest 200 cases; search to find older ones.</p>
      )}
      <div className="cases-layout">
        <ul className="cases-list" aria-label="Cases">
          {cases.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                className="cases-item"
                aria-pressed={item.id === openId}
                onClick={() => setPanel({ kind: 'view', item, list: result })}
              >
                <span className="cases-title">{item.title}</span>
                <span className="cases-note">
                  {item.service} · {item.status} · {formatTime(item.opened_at)}
                </span>
              </button>
            </li>
          ))}
        </ul>
        <section ref={detail} tabIndex={-1} className="cases-detail" aria-label="Case detail">
          {panel.kind === 'none' && (
            <p className="cases-note">Select a case to see its details.</p>
          )}
          {panel.kind === 'new' && (
            <CaseForm existing={null} onSaved={(item) => saved(item, null)} onCancel={() => setPanel({ kind: 'none' })} />
          )}
          {panel.kind === 'edit' && (
            <CaseForm
              key={panel.item.id}
              existing={panel.item}
              changedElsewhere={newer?.item != null && differ(panel.item, newer.item)}
              onSaved={(item) => saved(item, panel.item.id)}
              onCancel={() => setPanel({ kind: 'view', item: panel.item, list: panel.list })}
            />
          )}
          {panel.kind === 'view' && (
            <>
              {newer !== null && newer.item === null && (
                <p className="cases-note" role="status">
                  Not in the list shown here, so changes made somewhere else do not appear.
                </p>
              )}
              <CaseDetail
                key={panel.item.id}
                item={newer?.item ?? panel.item}
                onEdit={() =>
                  setPanel({ kind: 'edit', item: newer?.item ?? panel.item, list: result })
                }
                onSaved={(item) => saved(item, panel.item.id)}
              />
            </>
          )}
        </section>
      </div>
    </div>
  )
}
