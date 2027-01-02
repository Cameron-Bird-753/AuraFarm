import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'

import { getJson, onHubAnswer } from '../api/client'
import { startRefresh, TOP_BAR_MS, type Refresher } from '../api/refresh'
import type { HubHealth } from '../api/types'
import { RETRY_MS, useSession } from '../auth/useSession'

/** What the UI knows about the hub: the answers of `/api/health`, shared. */
export type HubState =
  | { state: 'checking' }
  /** `oldNews`: when it last answered, while that is too long ago to rely on (after sleep). */
  | { state: 'up'; health: HubHealth; oldNews: number | null }
  /** `health` and `lastNews` are from before it stopped answering; null when it never did. */
  | { state: 'down'; health: HubHealth | null; lastNews: number | null }

const HubContext = createContext<HubState>({ state: 'checking' })

/** The longest wait between two questions to a hub that does not answer. */
const SLOWEST_MS = 30_000

/** `/api/health` asks nobody else, so a hub that needs longer is not answering. */
const LIMIT_MS = 10_000

const sameHub = (left: HubHealth, right: HubHealth) =>
  left.version === right.version && left.mode === right.mode && left.contract === right.contract

/**
 * Keeps asking `/api/health` and shares the result with every page below it. A page
 * that gets no answer makes it ask at once. While the session cannot be read either,
 * the session provider does the asking and starts this afresh.
 */
export function HubModeProvider({ children }: { children: ReactNode }) {
  const [hub, setHub] = useState<HubState>({ state: 'checking' })
  const refresher = useRef<Refresher | null>(null)
  const { session, onHubUp } = useSession()
  const sessionDown = session.state === 'down'

  useEffect(() => {
    let known: HubHealth | null = null
    let lastNews: number | null = null
    let up: boolean | null = null
    const started = startRefresh<HubHealth>({
      load: (signal) => getJson<HubHealth>('/api/health', signal),
      every: TOP_BAR_MS,
      retry: RETRY_MS,
      slowest: SLOWEST_MS,
      limit: LIMIT_MS,
      onData: (health) => {
        known = health
        lastNews = Date.now()
        up = true
        onHubUp()
        // The same object when nothing changed: the pages need not draw again.
        setHub((old) =>
          old.state === 'up' && old.oldNews === null && sameHub(old.health, health)
            ? old
            : { state: 'up', health, oldNews: null },
        )
      },
      onError: () => {
        up = false
        setHub({ state: 'down', health: known, lastNews })
      },
      onOld: () => setHub((old) => (old.state === 'up' ? { ...old, oldNews: lastNews } : old)),
    })
    refresher.current = started
    const stopListening = onHubAnswer((answered) => {
      if (answered && known !== null) {
        lastNews = Date.now()
      }
      if (up !== null && up !== answered) {
        started.soon()
      }
    })
    return () => {
      stopListening()
      started.stop()
      refresher.current = null
    }
  }, [onHubUp])

  useEffect(() => {
    refresher.current?.hold(sessionDown)
  }, [sessionDown])

  return <HubContext.Provider value={hub}>{children}</HubContext.Provider>
}

/** The shared hub state (health, or checking / down). */
export function useHubState(): HubState {
  return useContext(HubContext)
}

/**
 * The hub mode. Only a hub that said `demo` counts as demo; while the mode is
 * unknown (checking, never reached) pages treat it as live and show no sample data.
 * A hub that stops answering keeps its mode, so the pages keep what they show.
 */
export function useHubMode(): 'demo' | 'live' {
  const hub = useHubState()
  return hub.state !== 'checking' && hub.health?.mode === 'demo' ? 'demo' : 'live'
}
