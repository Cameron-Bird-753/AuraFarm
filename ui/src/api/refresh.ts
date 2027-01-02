import { markAutomatic } from './client'

// The one timer behind everything on screen that updates itself. It is plain
// code without React, so that the top bar and the pages share the same rules:
// one request at a time, none in a hidden tab, fewer while nothing answers.

/** How often the top bar asks whether the hub is there. */
export const TOP_BAR_MS = 15_000

/** How often a page with live data reads it again. */
export const PAGE_MS = 30_000

/** The longest wait between two tries of a page whose data cannot be read. */
export const SLOWEST_MS = 300_000

/** How long one answer may take; the hub gives up on a service after 5 s. */
export const LIMIT_MS = 30_000

export interface RefreshOptions<T> {
  load: (signal: AbortSignal) => Promise<T>
  /** The wait after an answer; null asks once, and then only when told to. */
  every: number | null
  /** The wait after a first failure. It doubles with each further one... */
  retry: number
  /** ...up to this. */
  slowest: number
  limit: number
  onData: (data: T) => void
  onError: (error: Error) => void
  /** Called before asking when the last answer is older than it should be, e.g. after sleep. */
  onOld?: () => void
}

export interface Refresher {
  /** Ask now. A request that still runs is dropped: its answer may be from before a change. */
  now: () => void
  /** There is a reason to try before it is time: ask now, unless a request is running. */
  soon: () => void
  /** While held nothing is asked by itself; letting go asks at once. */
  hold: (on: boolean) => void
  stop: () => void
}

/** Ask at once, and then again and again until `stop`. */
export function startRefresh<T>(options: RefreshOptions<T>): Refresher {
  const { load, every, retry, slowest, limit, onData, onError, onOld } = options
  let running: AbortController | null = null
  let limitTimer: number | undefined
  let timer: number | undefined
  let held = false
  let failures = 0
  /** The timer went off in a hidden tab. */
  let missed = false
  let settledAt = 0
  let answeredAt: number | null = null

  const wait = () =>
    failures === 0 ? every : every === null ? null : Math.min(retry * 2 ** (failures - 1), slowest)
  /** The size of the gap only: a clock that was set back must not stop the updates. */
  const since = (time: number) => Math.abs(Date.now() - time)

  function drop() {
    const last = running
    running = null
    window.clearTimeout(limitTimer)
    last?.abort()
  }

  function plan() {
    window.clearTimeout(timer)
    const next = wait()
    if (!held && next !== null) {
      timer = window.setTimeout(onTimer, next)
    }
  }

  function settle() {
    running = null
    window.clearTimeout(limitTimer)
    settledAt = Date.now()
  }

  function fail(error: unknown) {
    settle()
    failures += 1
    plan()
    onError(error instanceof Error ? error : new Error(String(error)))
  }

  /** `byItself`: no user asked for it, see `markAutomatic`. */
  function ask(byItself: boolean) {
    drop()
    window.clearTimeout(timer)
    missed = false
    if (every !== null && answeredAt !== null && since(answeredAt) > 2 * every) {
      onOld?.()
    }
    const controller = new AbortController()
    running = controller
    if (byItself) {
      markAutomatic(controller.signal)
    }
    limitTimer = window.setTimeout(() => {
      fail(new Error(`the hub did not answer in ${limit / 1000} s`))
      controller.abort()
    }, limit)
    load(controller.signal).then(
      (data) => {
        if (running === controller) {
          settle()
          failures = 0
          answeredAt = settledAt
          plan()
          onData(data)
        }
      },
      (error: unknown) => {
        if (running === controller) {
          fail(error)
        }
      },
    )
  }

  function askUnlessRunning() {
    if (running === null) {
      ask(true)
    }
  }

  /** What failed before says nothing about now, so the waits start short again. */
  function soon() {
    if (running === null) {
      failures = 0
      ask(true)
    }
  }

  function onTimer() {
    if (document.hidden) {
      missed = true
    } else {
      askUnlessRunning()
    }
  }

  /** The tab is looked at again, or the computer is back: catch up on what was missed. */
  function onLook() {
    const next = wait()
    if (!document.hidden && !held && next !== null && (missed || since(settledAt) >= next)) {
      askUnlessRunning()
    }
  }

  document.addEventListener('visibilitychange', onLook)
  window.addEventListener('focus', onLook)
  window.addEventListener('online', onLook)
  ask(false)

  return {
    now: () => ask(false),
    soon,
    hold(on) {
      if (held === on) {
        return
      }
      held = on
      if (on) {
        window.clearTimeout(timer)
      } else if (every !== null || failures > 0) {
        if (document.hidden) {
          missed = true
        } else {
          soon()
        }
      }
    },
    stop() {
      drop()
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onLook)
      window.removeEventListener('focus', onLook)
      window.removeEventListener('online', onLook)
    },
  }
}
