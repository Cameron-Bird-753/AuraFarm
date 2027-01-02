import { useCallback } from 'react'

import { useLive, type Old } from '../data/useLive'
import { getJson } from './client'

/** The state of one GET request made by `useApi`. */
export type ApiState<T> =
  | { state: 'loading' }
  | { state: 'error'; message: string; retry: () => void }
  /** `old` is set when this is the last answer, but not the state of now. */
  | { state: 'ready'; data: T; old: Old | null }

/**
 * GET `path` on mount (aborted on unmount or when `path` changes), again on `retry`, and
 * every `every` ms when that is given. Once there is data it stays on screen: a later
 * failure only makes it `old`.
 */
export function useApi<T>(path: string, every: number | null = null): ApiState<T> {
  const load = useCallback((signal: AbortSignal) => getJson<T>(path, signal), [path])
  const { data, error, old, refresh } = useLive(load, every)
  if (data !== null) {
    return { state: 'ready', data, old }
  }
  return error === null
    ? { state: 'loading' }
    : { state: 'error', message: error.message, retry: refresh }
}
