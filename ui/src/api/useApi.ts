import { useEffect, useState } from 'react'

import { getJson } from './client'

/** The state of one GET request made by `useApi`. */
export type ApiState<T> =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; data: T }

/** GET `path` once on mount (aborted on unmount or when `path` changes). */
export function useApi<T>(path: string): ApiState<T> {
  const [result, setResult] = useState<{ path: string; value: ApiState<T> } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getJson<T>(path, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setResult({ path, value: { state: 'ready', data } })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          const message = error instanceof Error ? error.message : String(error)
          setResult({ path, value: { state: 'error', message } })
        }
      })
    return () => {
      controller.abort()
    }
  }, [path])

  return result !== null && result.path === path ? result.value : { state: 'loading' }
}
