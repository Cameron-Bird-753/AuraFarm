import { useEffect, useState } from 'react'

import { useDeclareSample } from '../app/SampleData'
import type { DataResult, HubMode } from './types'
import { useHubMode } from './useHubMode'

export interface FeatureData<T> {
  /** Null while loading or after an error. */
  result: DataResult<T> | null
  /** Plain-text message when the load failed, else null. */
  error: string | null
}

/**
 * Load a feature through one of the `ui/src/data` functions for the current
 * hub mode (`load` must be a stable function, e.g. an export of data/index.ts).
 * It declares sample data to the top bar while the result's source is 'sample'.
 */
export function useFeatureData<T>(
  load: (mode: HubMode) => Promise<DataResult<T>>,
): FeatureData<T> {
  const mode = useHubMode()
  const [state, setState] = useState<FeatureData<T>>({ result: null, error: null })

  useEffect(() => {
    let cancelled = false
    setState({ result: null, error: null })
    load(mode)
      .then((result) => {
        if (!cancelled) {
          setState({ result, error: null })
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setState({ result: null, error: error instanceof Error ? error.message : String(error) })
        }
      })
    return () => {
      cancelled = true
    }
  }, [mode, load])

  useDeclareSample(state.result?.source === 'sample')
  return state
}
