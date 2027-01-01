import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'

import { ApiError, getJson, onSessionEnded, send, sendJson, sessionChanged } from '../api/client'
import type { AuthSession, SessionUser } from '../api/types'

/** What the UI knows about the sign-in. Kept in memory only: the cookie is the hub's. */
export type SessionState =
  | { state: 'checking' }
  /** The hub did not answer: the app shows its "Hub unreachable" state, without a user. */
  | { state: 'down' }
  /** The hub answers, but without its database it cannot say who is signed in. */
  | { state: 'unavailable' }
  | {
      state: 'signed-out'
      setupNeeded: boolean
      /** The hub ended the session; the user did not sign out. */
      ended: boolean
    }
  | { state: 'signed-in'; auth: 'on' | 'off'; user: SessionUser }

interface SessionValue {
  session: SessionState
  /** How often the hub came back: what was read before that is out of date. */
  recoveries: number
  /** Sign in; rejects with the hub's error and leaves the state alone. */
  signIn: (username: string, password: string) => Promise<void>
  /** Sign out; rejects when the hub could not end the session. */
  signOut: () => Promise<void>
}

const SessionContext = createContext<SessionValue>({
  session: { state: 'down' },
  recoveries: 0,
  signIn: () => Promise.reject(new Error('no session provider')),
  signOut: () => Promise.reject(new Error('no session provider')),
})

function fromHub(body: AuthSession): SessionState {
  return body.user === null
    ? { state: 'signed-out', setupNeeded: body.setup_needed, ended: false }
    : { state: 'signed-in', auth: body.auth, user: body.user }
}

/** The hub's own 503. One from a proxy in front of it means that the hub is down. */
function isUnavailable(error: unknown): boolean {
  return error instanceof ApiError && error.status === 503 && error.message === 'login is unavailable'
}

/** How long to wait before asking again, when the hub could not say who is signed in. */
export const RETRY_MS = 5_000

/**
 * Reads `/api/auth/session` once, or until the hub answers, and ends the session
 * when any call answers 401.
 */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState>({ state: 'checking' })
  const [recoveries, setRecoveries] = useState(0)
  // The state of this moment, for callbacks that run between two renders.
  const latest = useRef<SessionState>(session)

  const change = useCallback((next: SessionState) => {
    latest.current = next
    setSession(next)
  }, [])

  useEffect(() => {
    let running: AbortController | null = null
    let timer: number | undefined

    /** Take over what a reading found; the same as before changes nothing. */
    function settle(next: SessionState) {
      const { state } = latest.current
      if (state === next.state) {
        return
      }
      if (state === 'down') {
        setRecoveries((count) => count + 1)
      }
      change(next)
    }

    function read() {
      if (running !== null) {
        return
      }
      window.clearTimeout(timer)
      const controller = new AbortController()
      running = controller
      getJson<AuthSession>('/api/auth/session', controller.signal)
        .then((body) => {
          if (controller.signal.aborted) {
            return
          }
          running = null
          settle(fromHub(body))
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) {
            return
          }
          running = null
          settle({ state: isUnavailable(error) ? 'unavailable' : 'down' })
          timer = window.setTimeout(read, RETRY_MS)
        })
    }

    function readAgain() {
      if (latest.current.state === 'down' || latest.current.state === 'unavailable') {
        read()
      }
    }

    const unsubscribe = onSessionEnded(() => {
      if (latest.current.state === 'signed-in') {
        sessionChanged()
        change({ state: 'signed-out', setupNeeded: false, ended: true })
      } else {
        // The hub is back. Ask it who is signed in: maybe nobody ever was.
        readAgain()
      }
    })
    window.addEventListener('focus', readAgain)
    read()
    return () => {
      running?.abort()
      window.clearTimeout(timer)
      window.removeEventListener('focus', readAgain)
      unsubscribe()
    }
  }, [change])

  const signIn = useCallback(async (username: string, password: string) => {
    const body = await sendJson<{ user: SessionUser }>('POST', '/api/auth/login', {
      username,
      password,
    })
    sessionChanged()
    change({ state: 'signed-in', auth: 'on', user: body.user })
  }, [change])

  const signOut = useCallback(async () => {
    await send('POST', '/api/auth/logout', {})
    sessionChanged()
    change({ state: 'signed-out', setupNeeded: false, ended: false })
  }, [change])

  const value = useMemo(
    () => ({ session, recoveries, signIn, signOut }),
    [session, recoveries, signIn, signOut],
  )
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

/** The shared session, with the two calls that change it. */
export function useSession(): SessionValue {
  return useContext(SessionContext)
}
