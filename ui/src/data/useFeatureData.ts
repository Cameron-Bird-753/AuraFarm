import { useEffect, useState } from 'react'

import { useDeclareSample } from '../app/SampleData'
import type { DataResult, HubMode } from './types'
import { useHubMode } from './useHubMode'

/**
 * Load a feature through one of the `ui/src/data` functions for the current
 * hub mode (`load` must be a stable function, e.g. an export of data/index.ts). Returns null while loading. It declares sample data to the top bar
 * while the result's source is 'sample'.
 */
export function useFeatureData<T>(
  load: (mode: HubMode) => Promise<DataResult<T>>,
): DataResult<T> | null {
  const mode = useHubMode()
  const [result, setResult] = useState<DataResult<T> | null>(null)

  useEffect(() => {
    let cancelled = false
    setResult(null)
    load(mode).then((next) => {
      if (!cancelled) {
        setResult(next)
      }
    })
    return () => {
      cancelled = true
    }
  }, [mode, load])

  useDeclareSample(result?.source === 'sample')
  return result
}
