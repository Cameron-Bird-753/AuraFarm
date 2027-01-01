import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

import { getJson } from '../api/client'
import type { HubHealth } from '../api/types'
import { RETRY_MS, useSession } from '../auth/useSession'

/** What the UI knows about the hub: one answer of `/api/health`, shared. */
export type HubState =
  | { state: 'checking' }
  | { state: 'up'; health: HubHealth }
  | { state: 'down' }

const HubContext = createContext<HubState>({ state: 'checking' })

/**
 * Reads `/api/health` once, or until the hub answers, and shares the result with
 * every page below it. While the session cannot be read either, the session
 * provider does the asking and starts this afresh.
 */
export function HubModeProvider({ children }: { children: ReactNode }) {
  const [hub, setHub] = useState<HubState>({ state: 'checking' })
  const [attempt, setAttempt] = useState(0)
  const sessionDown = useSession().session.state === 'down'

  useEffect(() => {
    const controller = new AbortController()
    getJson<HubHealth>('/api/health', controller.signal)
      .then((health) => {
        if (!controller.signal.aborted) {
          setHub({ state: 'up', health })
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setHub({ state: 'down' })
        }
      })
    return () => {
      controller.abort()
    }
  }, [attempt])

  useEffect(() => {
    if (hub.state !== 'down' || sessionDown) {
      return undefined
    }
    const timer = window.setTimeout(() => setAttempt((count) => count + 1), RETRY_MS)
    return () => {
      window.clearTimeout(timer)
    }
  }, [hub, sessionDown])

  return <HubContext.Provider value={hub}>{children}</HubContext.Provider>
}

/** The shared hub state (health, or checking / down). */
export function useHubState(): HubState {
  return useContext(HubContext)
}

/**
 * The hub mode. Only a hub that said `demo` counts as demo; while the mode is
 * unknown (checking, unreachable) pages treat it as live and show no sample data.
 */
export function useHubMode(): 'demo' | 'live' {
  const hub = useHubState()
  return hub.state === 'up' && hub.health.mode === 'demo' ? 'demo' : 'live'
}
