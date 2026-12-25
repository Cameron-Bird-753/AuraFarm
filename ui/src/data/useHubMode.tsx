import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

import { getJson } from '../api/client'
import type { HubHealth } from '../api/types'

/** What the UI knows about the hub: one `/api/health` fetch, shared. */
export type HubState =
  | { state: 'checking' }
  | { state: 'up'; health: HubHealth }
  | { state: 'down' }

const HubContext = createContext<HubState>({ state: 'checking' })

/** Reads `/api/health` once and shares the result with every page below it. */
export function HubModeProvider({ children }: { children: ReactNode }) {
  const [hub, setHub] = useState<HubState>({ state: 'checking' })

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
  }, [])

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
