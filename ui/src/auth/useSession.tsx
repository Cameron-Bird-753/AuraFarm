import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

import { getJson, onSessionEnded, send, sendJson, sessionChanged } from '../api/client'
import type { AuthSession, SessionUser } from '../api/types'

/** What the UI knows about the sign-in. Kept in memory only: the cookie is the hub's. */
export type SessionState =
  | { state: 'checking' }
  /** The hub did not answer: the app shows its "Hub unreachable" state, without a user. */
  | { state: 'down' }
  | {
      state: 'signed-out'
      setupNeeded: boolean
      /** The hub ended the session; the user did not sign out. */
      ended: boolean
    }
  | { state: 'signed-in'; auth: 'on' | 'off'; user: SessionUser }

interface SessionValue {
  session: SessionState
  /** Sign in; rejects with the hub's error and leaves the state alone. */
  signIn: (username: string, password: string) => Promise<void>
  /** Sign out; rejects when the hub could not end the session. */
  signOut: () => Promise<void>
}

const SessionContext = createContext<SessionValue>({
  session: { state: 'down' },
  signIn: () => Promise.reject(new Error('no session provider')),
  signOut: () => Promise.reject(new Error('no session provider')),
})

function fromHub(body: AuthSession): SessionState {
  return body.user === null
    ? { state: 'signed-out', setupNeeded: body.setup_needed, ended: false }
    : { state: 'signed-in', auth: body.auth, user: body.user }
}

/** Reads `/api/auth/session` once, and ends the session when any call answers 401. */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<SessionState>({ state: 'checking' })

  useEffect(() => {
    const controller = new AbortController()
    getJson<AuthSession>('/api/auth/session', controller.signal)
      .then((body) => {
        if (!controller.signal.aborted) {
          setSession(fromHub(body))
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setSession({ state: 'down' })
        }
      })
    return () => {
      controller.abort()
    }
  }, [])

  useEffect(
    () =>
      onSessionEnded(() => {
        sessionChanged()
        // Already signed out: the login page keeps what it says.
        setSession((current) =>
          current.state === 'signed-out'
            ? current
            : { state: 'signed-out', setupNeeded: false, ended: true },
        )
      }),
    [],
  )

  const signIn = useCallback(async (username: string, password: string) => {
    const body = await sendJson<{ user: SessionUser }>('POST', '/api/auth/login', {
      username,
      password,
    })
    sessionChanged()
    setSession({ state: 'signed-in', auth: 'on', user: body.user })
  }, [])

  const signOut = useCallback(async () => {
    await send('POST', '/api/auth/logout', {})
    sessionChanged()
    setSession({ state: 'signed-out', setupNeeded: false, ended: false })
  }, [])

  const value = useMemo(() => ({ session, signIn, signOut }), [session, signIn, signOut])
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
}

/** The shared session, with the two calls that change it. */
export function useSession(): SessionValue {
  return useContext(SessionContext)
}
