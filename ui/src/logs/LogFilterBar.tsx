import { useCallback, useEffect, useState } from 'react'

import { SEVERITIES, type LogStatus } from '../data/logs'
import { MAX_FILTER, type LogFilters, type Range } from './filters'

/** How long typing has to rest before the hub is asked. */
const TYPING_MS = 300

const RANGE_LABELS: readonly [Range, string][] = [
  ['', 'All'],
  ['15m', 'Last 15 minutes'],
  ['1h', 'Last hour'],
  ['24h', 'Last 24 hours'],
  ['7d', 'Last 7 days'],
  ['custom', 'From and to…'],
]

/** A UTC time as the local value of a `datetime-local` field. */
function toLocal(iso: string): string {
  if (iso === '') {
    return ''
  }
  const date = new Date(iso)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

function fromLocal(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toISOString()
}

/** The search field: it has the letters at once, the page a moment later. */
function TextFilter({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [text, setText] = useState(value)
  const [known, setKnown] = useState(value)
  if (value !== known) {
    // The address changed, for example through "Clear filters".
    setKnown(value)
    setText(value)
  }
  useEffect(() => {
    if (text === value) {
      return undefined
    }
    const timer = window.setTimeout(() => onChange(text), TYPING_MS)
    return () => {
      window.clearTimeout(timer)
    }
  }, [text, value, onChange])
  return (
    <input
      id="logs-text"
      type="search"
      maxLength={MAX_FILTER}
      value={text}
      onChange={(event) => setText(event.target.value)}
    />
  )
}

/** A list of inventory names; a value from the address that is not among them stays visible. */
function NameFilter({
  id,
  value,
  names,
  onChange,
}: {
  id: string
  value: string
  names: LogStatus['hosts']
  onChange: (value: string) => void
}) {
  return (
    <select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">All</option>
      {value !== '' && !names.some((item) => item.id === value) && (
        <option value={value}>{value}</option>
      )}
      {names.map((item) => (
        <option key={item.id} value={item.id}>
          {item.name}
        </option>
      ))}
    </select>
  )
}

/** All filters. What they say is in the address, not here. */
export function LogFilterBar({
  filters,
  status,
  onChange,
}: {
  filters: LogFilters
  status: LogStatus | null
  onChange: (changes: Partial<LogFilters>) => void
}) {
  const [names, setNames] = useState(status)
  if (status !== null && status !== names) {
    // Kept while the status cannot be read, so that the lists do not become empty.
    setNames(status)
  }
  const changeText = useCallback((q: string) => onChange({ q }), [onChange])
  return (
    <form className="logs-filters" role="search" onSubmit={(event) => event.preventDefault()}>
      <div className="logs-filter">
        <label htmlFor="logs-range">Time</label>
        <select
          id="logs-range"
          value={filters.range}
          onChange={(event) => onChange({ range: event.target.value as Range, from: '', to: '' })}
        >
          {RANGE_LABELS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {filters.range === 'custom' &&
        (['from', 'to'] as const).map((side) => (
          <div key={side} className="logs-filter">
            <label htmlFor={`logs-${side}`}>{side === 'from' ? 'From' : 'To'}</label>
            <input
              id={`logs-${side}`}
              type="datetime-local"
              value={toLocal(filters[side])}
              onChange={(event) => onChange({ [side]: fromLocal(event.target.value) })}
            />
          </div>
        ))}
      <div className="logs-filter">
        <label htmlFor="logs-service">Service</label>
        <NameFilter
          id="logs-service"
          value={filters.service}
          names={names?.services ?? []}
          onChange={(service) => onChange({ service })}
        />
      </div>
      <div className="logs-filter">
        <label htmlFor="logs-host">Host</label>
        <NameFilter
          id="logs-host"
          value={filters.host}
          names={names?.hosts ?? []}
          onChange={(host) => onChange({ host })}
        />
      </div>
      <div className="logs-filter">
        <label htmlFor="logs-severity">Severity</label>
        <select
          id="logs-severity"
          value={filters.severity}
          onChange={(event) =>
            onChange({ severity: event.target.value as LogFilters['severity'] })
          }
        >
          <option value="">All</option>
          {SEVERITIES.slice(0, -1).map((name, index) => (
            <option key={name} value={name}>
              {index === 0 ? name : `${name} and worse`}
            </option>
          ))}
        </select>
      </div>
      <div className="logs-filter logs-filter-text">
        <label htmlFor="logs-text">Text</label>
        <TextFilter value={filters.q} onChange={changeText} />
      </div>
    </form>
  )
}
