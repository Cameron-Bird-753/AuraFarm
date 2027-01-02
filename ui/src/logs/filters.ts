import { useCallback, useEffect, useState } from 'react'

import { SEVERITIES, type LogSeverity } from '../data/logs'

/** The time ranges that end now, in milliseconds. */
export const RANGES = {
  '15m': 15 * 60_000,
  '1h': 60 * 60_000,
  '24h': 24 * 60 * 60_000,
  '7d': 7 * 24 * 60 * 60_000,
} as const

export type Range = '' | keyof typeof RANGES | 'custom'

/** What the page shows. All of it is in the address, so a view can be kept or sent. */
export interface LogFilters {
  range: Range
  /** ISO times in UTC for the range `custom`; '' is open. */
  from: string
  to: string
  service: string
  host: string
  severity: '' | LogSeverity
  q: string
  view: 'lines' | 'groups'
}

export const NO_FILTERS: LogFilters = {
  range: '',
  from: '',
  to: '',
  service: '',
  host: '',
  severity: '',
  q: '',
  view: 'lines',
}

const PAGE = '#/logs'

/** The longest text the hub takes for a filter. */
export const MAX_FILTER = 200

function time(value: string | null): string {
  const moment = new Date(value ?? '')
  return Number.isNaN(moment.getTime()) ? '' : moment.toISOString()
}

/** The filters in an address; what makes no sense there is left out. */
export function filtersFromHash(hash: string): LogFilters {
  const values = new URLSearchParams(hash.startsWith(`${PAGE}?`) ? hash.slice(PAGE.length + 1) : '')
  const text = (name: string) => (values.get(name) ?? '').slice(0, MAX_FILTER)
  const range = text('range')
  return {
    range: range === 'custom' || Object.hasOwn(RANGES, range) ? (range as Range) : '',
    from: range === 'custom' ? time(values.get('from')) : '',
    to: range === 'custom' ? time(values.get('to')) : '',
    service: text('service'),
    host: text('host'),
    severity: SEVERITIES.find((name) => name === values.get('severity')) ?? '',
    q: text('q'),
    view: values.get('view') === 'groups' ? 'groups' : 'lines',
  }
}

/** The address of `filters`; only what differs from the plain page is in it. */
export function hashFromFilters(filters: LogFilters): string {
  const values = new URLSearchParams()
  for (const [name, value] of Object.entries(filters)) {
    if (value !== NO_FILTERS[name as keyof LogFilters]) {
      values.set(name, value)
    }
  }
  const query = values.toString()
  return query === '' ? PAGE : `${PAGE}?${query}`
}

/** What to ask the hub for; a range such as "last hour" is counted back from `now`. */
export function queryFromFilters(filters: LogFilters, now: number): URLSearchParams {
  const query = new URLSearchParams()
  const { range } = filters
  const ends = range === 'custom' || range === ''
  const since = ends ? filters.from : new Date(now - RANGES[range]).toISOString()
  const wanted = {
    since,
    until: filters.to,
    service: filters.service,
    host: filters.host,
    severity: filters.severity,
    q: filters.q.trim(),
  }
  for (const [name, value] of Object.entries(wanted)) {
    if (value !== '') {
      query.set(name, value)
    }
  }
  return query
}

/** Whether anything but the view is chosen. */
export function isFiltered(filters: LogFilters): boolean {
  return queryFromFilters(filters, 0).size > 0
}

/** The filters of the address, and a way to change some of them. */
export function useLogFilters(): [LogFilters, (changes: Partial<LogFilters>) => void] {
  const [filters, setFilters] = useState(() => filtersFromHash(window.location.hash))

  useEffect(() => {
    function read() {
      if (window.location.hash.startsWith(PAGE)) {
        setFilters(filtersFromHash(window.location.hash))
      }
    }
    window.addEventListener('hashchange', read)
    return () => {
      window.removeEventListener('hashchange', read)
    }
  }, [])

  const change = useCallback((changes: Partial<LogFilters>) => {
    const next = { ...filtersFromHash(window.location.hash), ...changes }
    // Replaced, not added: "back" leaves the page instead of undoing letter by letter.
    window.history.replaceState(window.history.state, '', hashFromFilters(next))
    setFilters(next)
  }, [])

  return [filters, change]
}
