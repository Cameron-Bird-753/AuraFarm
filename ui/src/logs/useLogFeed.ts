import { useCallback, useEffect, useRef, useState } from 'react'

import { markAutomatic } from '../api/client'
import {
  getLogGroups,
  getLogs,
  getLogStatus,
  type LogGroups,
  type LogLine,
  type LogStatus,
} from '../data/logs'
import { queryFromFilters, type LogFilters } from './filters'

/** How often the list reads itself again. */
export const REFRESH_MS = 10_000
/** Lines per page, and the most that one list shows. */
export const PAGE_LINES = 100
export const MAX_LINES = 1000
/** How long one answer may take; the hub stops a search after 3 s. */
const LIMIT_MS = 20_000

/** What the last answer said, for the filters it was asked with. */
interface Answer {
  filters: LogFilters
  lines: LogLine[]
  next: string | null
  groups: LogGroups | null
}

interface Feed {
  /** Null until the first answer, and after a failure for new filters. */
  answer: Answer | null
  status: LogStatus | null
  /** Why the last read failed. `answer` may still hold what was there before. */
  error: string | null
  olderError: string | null
}

const START: Feed = { answer: null, status: null, error: null, olderError: null }

/** `older`: paused because older lines were loaded. */
export type Paused = false | 'asked' | 'older'

function errorText(error: unknown, signal: AbortSignal): string {
  if (signal.aborted) {
    return 'the hub did not answer in time'
  }
  return error instanceof Error ? error.message : String(error)
}

/**
 * Reads the log for `filters`: at once, then every `REFRESH_MS` while it is not
 * paused and the tab is visible. One request runs at a time; a new one ends the old.
 */
export function useLogFeed(filters: LogFilters) {
  const [feed, setFeed] = useState<Feed>(START)
  const [busy, setBusy] = useState<null | 'new' | 'older'>(null)
  const [paused, setPaused] = useState<Paused>(false)
  const running = useRef<AbortController | null>(null)

  /** Run `work` as the only request; `settle` is skipped when another one took over. */
  const run = useCallback(
    async (kind: 'new' | 'older', work: (signal: AbortSignal) => Promise<() => void>) => {
      running.current?.abort()
      const controller = new AbortController()
      running.current = controller
      const limit = window.setTimeout(() => controller.abort(), LIMIT_MS)
      setBusy(kind)
      const settle = await work(controller.signal)
      window.clearTimeout(limit)
      if (running.current === controller) {
        running.current = null
        setBusy(null)
        settle()
      }
    },
    [],
  )

  /** `byItself`: the page reads again without being asked, see `markAutomatic`. */
  const load = useCallback(
    (byItself = false) =>
      run('new', async (signal) => {
        if (byItself) {
          markAutomatic(signal)
        }
        const query = queryFromFilters(filters, Date.now())
        const read = async (): Promise<Answer> => {
          if (filters.view === 'groups') {
            return { filters, lines: [], next: null, groups: await getLogGroups(query, signal) }
          }
          query.set('limit', String(PAGE_LINES))
          return { filters, ...(await getLogs(query, signal)), groups: null }
        }
        const [answer, status] = await Promise.allSettled([read(), getLogStatus(signal)])
        return () =>
          setFeed((current) => ({
            answer:
              answer.status === 'fulfilled'
                ? answer.value
                : // Lines of other filters would look like the answer.
                  current.answer?.filters === filters
                  ? current.answer
                  : null,
            status: status.status === 'fulfilled' ? status.value : null,
            error: answer.status === 'fulfilled' ? null : errorText(answer.reason, signal),
            olderError: null,
          }))
      }),
    [filters, run],
  )

  // While other filters load, the old list must not grow: its cursor is not theirs.
  const next = feed.answer?.filters === filters ? feed.answer.next : null
  const loadOlder = useCallback(() => {
    if (next === null) {
      return
    }
    setPaused((current) => (current === false ? 'older' : current))
    void run('older', async (signal) => {
      const query = queryFromFilters(filters, Date.now())
      query.set('limit', String(PAGE_LINES))
      query.set('before', next)
      try {
        const page = await getLogs(query, signal)
        return () =>
          setFeed((current) => ({
            ...current,
            olderError: null,
            answer: current.answer && {
              ...current.answer,
              lines: [...current.answer.lines, ...page.lines],
              next: page.next,
            },
          }))
      } catch (error) {
        return () => setFeed((current) => ({ ...current, olderError: errorText(error, signal) }))
      }
    })
  }, [filters, next, run])

  // New filters start a new list, which runs again even if the old one was held for reading.
  useEffect(() => {
    setPaused((current) => (current === 'older' ? false : current))
    void load()
    return () => {
      running.current?.abort()
      running.current = null
    }
  }, [load])

  useEffect(() => {
    if (paused !== false || busy !== null) {
      return undefined
    }
    const again = () => {
      if (!document.hidden) {
        void load(true)
      }
    }
    const timer = window.setInterval(again, REFRESH_MS)
    return () => {
      window.clearInterval(timer)
    }
  }, [paused, busy, load])

  const pause = useCallback(() => setPaused('asked'), [])
  const resume = useCallback(() => {
    setPaused(false)
    void load()
  }, [load])

  return { ...feed, busy, paused, load, loadOlder, pause, resume }
}
