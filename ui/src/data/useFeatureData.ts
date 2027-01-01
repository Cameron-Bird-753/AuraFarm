import { useCallback, useEffect, useState } from 'react'

import { useDeclareSample } from '../app/SampleData'
import type { DataResult, HubMode } from './types'
import { useHubMode, useHubState } from './useHubMode'

export interface FeatureData<T> {
  /** Null while loading or after an error. */
  result: DataResult<T> | null
  /** Plain-text message when the load failed, else null. */
  error: string | null
}

/** Loads a feature; `signal` ends the request when the page is left. */
type Load<T> = (mode: HubMode, signal: AbortSignal) => Promise<DataResult<T>>

/**
 * Load a feature through one of the `ui/src/data` functions for the current
 * hub mode (`load` must be a stable function, e.g. an export of data/index.ts).
 * Nothing is loaded while the mode is still being checked, so a page shows its
 * loading text instead of a wrong empty state.
 * It declares sample data to the top bar while the result's source is 'sample'.
 */
export function useFeatureData<T>(
  load: Load<T>,
): FeatureData<T> & { retry: () => void } {
  const mode = useHubMode()
  const checking = useHubState().state === 'checking'
  const [state, setState] = useState<FeatureData<T>>({ result: null, error: null })
  const [attempt, setAttempt] = useState(0)
  const retry = useCallback(() => setAttempt((count) => count + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setState({ result: null, error: null })
    if (checking) {
      return undefined
    }
    load(mode, signal)
      .then((result) => {
        if (!signal.aborted) {
          setState({ result, error: null })
        }
      })
      .catch((error: unknown) => {
        if (!signal.aborted) {
          setState({ result: null, error: error instanceof Error ? error.message : String(error) })
        }
      })
    return () => {
      controller.abort()
    }
  }, [mode, checking, load, attempt])

  useDeclareSample(state.result?.source === 'sample')
  return { ...state, retry }
}
