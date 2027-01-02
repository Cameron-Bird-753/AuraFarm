import { useMemo } from 'react'

import { useDeclareSample } from '../app/SampleData'
import type { DataResult, HubMode } from './types'
import { useHubMode, useHubState } from './useHubMode'
import { useLive, type Old } from './useLive'

export interface FeatureData<T> {
  /** Null while loading, and after an error when nothing was read before. */
  result: DataResult<T> | null
  /** Plain-text message when there is nothing to show, else null. */
  error: string | null
  /** Set when `result` is the last answer, but not the state of now. */
  old: Old | null
  /** Read again. What is on screen stays until the answer is there. */
  retry: () => void
}

/** Loads a feature; `signal` ends the request when the page is left. */
type Load<T> = (mode: HubMode, signal: AbortSignal) => Promise<DataResult<T>>

/**
 * Load a feature through one of the `ui/src/data` functions for the current
 * hub mode (`load` must be a stable function, e.g. an export of data/index.ts),
 * and again every `every` ms when that is given.
 * Nothing is loaded while the mode is still being checked, so a page shows its
 * loading text instead of a wrong empty state.
 * It declares sample data to the top bar while the result's source is 'sample'.
 */
export function useFeatureData<T>(load: Load<T>, every: number | null = null): FeatureData<T> {
  const mode = useHubMode()
  const checking = useHubState().state === 'checking'
  const loadNow = useMemo(
    () => (checking ? null : (signal: AbortSignal) => load(mode, signal)),
    [checking, load, mode],
  )
  const { data, error, old, refresh } = useLive(loadNow, every)

  useDeclareSample(data?.source === 'sample')

  return { result: data, error: data === null ? (error?.message ?? null) : null, old, retry: refresh }
}
