import { useCallback, useEffect, useRef, useState } from 'react'

import { UNREACHABLE } from '../api/client'
import { LIMIT_MS, PAGE_MS, SLOWEST_MS, startRefresh, type Refresher } from '../api/refresh'
import { useHubState } from './useHubMode'

/** Why data on screen must not be taken for the state of now. */
export interface Old {
  /** When it was read (ms since 1970). */
  readAt: number
  /** Why it could not be read again; null while that is still being tried. */
  message: string | null
}

/** Data that is kept up to date, or the last that could be read. */
export interface Live<T> {
  /** The last answer; null until there is one. A failed refresh keeps it. */
  data: T | null
  /** Why the last try failed; null when it did not. */
  error: Error | null
  /** Set while `data` is not the state of now. */
  old: Old | null
  /** True from a call of `refresh` until its answer. */
  asked: boolean
  /** Read again now, e.g. after a change: an answer that is still on its way is dropped. */
  refresh: () => void
}

type Load<T> = (signal: AbortSignal) => Promise<T>

interface Held<T> {
  /** What this state belongs to: another `load` starts with nothing. */
  load: Load<T> | null
  data: T | null
  error: Error | null
  readAt: number
  overdue: boolean
  asked: boolean
}

function nothing<T>(load: Load<T> | null): Held<T> {
  return { load, data: null, error: null, readAt: 0, overdue: false, asked: false }
}

/**
 * Read with `load` and read again every `every` ms (null: once). `load` must be a
 * stable function; a new one starts over, null waits. While the hub does not answer
 * only the top bar asks, and everything is read again when it is back.
 */
export function useLive<T>(load: Load<T> | null, every: number | null = PAGE_MS): Live<T> {
  const hubDown = useHubState().state === 'down'
  const [state, setState] = useState<Held<T>>(() => nothing(load))
  const refresher = useRef<Refresher | null>(null)

  useEffect(() => {
    if (load === null) {
      return undefined
    }
    /** Change the state of this `load`; what belongs to an earlier one is gone. */
    const change = (next: (held: Held<T>) => Held<T>) =>
      setState((held) => next(held.load === load ? held : nothing(load)))
    const started = startRefresh<T>({
      load,
      every,
      retry: every ?? 0,
      slowest: SLOWEST_MS,
      limit: LIMIT_MS,
      onData: (data) => setState({ ...nothing(load), data, readAt: Date.now() }),
      onError: (error) => change((held) => ({ ...held, error, asked: false })),
      onOld: () => change((held) => ({ ...held, overdue: true })),
    })
    refresher.current = started
    return () => {
      started.stop()
      refresher.current = null
    }
  }, [load, every])

  useEffect(() => {
    refresher.current?.hold(hubDown)
  }, [hubDown, load, every])

  const refresh = useCallback(() => {
    if (refresher.current === null) {
      return
    }
    setState((held) => ({
      ...held,
      // Data that could not be refreshed stays old until there is an answer.
      overdue: held.overdue || held.error !== null,
      error: null,
      asked: true,
    }))
    refresher.current.now()
  }, [])

  const { data, error, readAt, overdue, asked } = state.load === load ? state : nothing(load)
  const isOld = data !== null && (error !== null || overdue || hubDown)
  return {
    data,
    error,
    old: isOld ? { readAt, message: error?.message ?? (hubDown ? UNREACHABLE : null) } : null,
    asked,
    refresh,
  }
}
